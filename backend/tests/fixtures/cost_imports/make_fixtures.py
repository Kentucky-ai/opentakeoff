"""Build the synthetic contractor cost/labor fixtures (fictional vendors and prices; no real price lists).

    python backend/tests/fixtures/cost_imports/make_fixtures.py

Regenerates every file next to this script. The expected rows each file must import are in expected.json, written
from the same tables, so a fixture and its expectation never drift apart. Needs openpyxl, xlwt (dev only), reportlab
and Pillow. The generated binaries are committed; tests never regenerate them.
"""
from __future__ import annotations

import io
import json
from pathlib import Path

HERE = Path(__file__).resolve().parent

# ── the price list every format carries (fictional supplier) ──────────────────────────────────────────────────────
VENDOR = "Northgate Floor Supply (fictional)"
FLOORING = [  # section, item #, description, unit, price
    ("CARPET TILE", "NG-CT-2424", "Carpet tile 24x24, loop pile", "SY", 21.40),
    ("CARPET TILE", "NG-CT-1836", "Carpet plank 18x36, cut/loop", "SY", 24.95),
    ("CARPET TILE", "NG-CT-ADH", "Pressure-sensitive tile adhesive, 4 gal", "PAIL", 118.00),
    ("RESILIENT", "NG-LVT-0748", "LVT plank 7x48, 20 mil wear", "SF", 3.25),
    ("RESILIENT", "NG-LVT-1224", "LVT tile 12x24, 12 mil wear", "SF", 2.89),
    ("RESILIENT", "NG-RB-4", "Rubber base 4\" coved, 120' roll", "LF", 1.62),
    ("RESILIENT", "NG-VCT-12", "VCT 12x12 standard", "SF", 1.18),
    ("RESILIENT", "NG-SHT-6", "Sheet vinyl 6' wide, heat-weld", "SY", 38.50),
    ("PREP", "NG-PCH-50", "Patching compound, 50 lb bag", "BAG", 32.75),
    ("PREP", "NG-SLU-50", "Self-leveling underlayment, 50 lb", "BAG", 1234.50 / 30),  # 41.15
]
TILE = [
    ("PORCELAIN", "RT-P-1224", "Porcelain tile 12x24 matte", "SF", 4.85),
    ("PORCELAIN", "RT-P-0636", "Porcelain wall tile 6x36", "SF", 6.10),
    ("SETTING", "RT-TS-50", "Polymer-modified thinset, 50 lb", "BAG", 27.40),
    ("SETTING", "RT-GR-25", "Sanded grout, 25 lb", "BAG", 22.15),
    ("SETTING", "RT-MEM-200", "Crack isolation membrane, 200 SF roll", "ROLL", 1460.00),
]
# Labor sent three ways: an hourly wage table, installed $/unit, and a crew day rate.
LABOR_HOURLY = [  # class, base wage $/hr, burden %, fringe $/hr
    ("Floor installer - journeyman", 34.50, 28, 9.25),
    ("Floor installer - apprentice", 22.00, 28, 6.10),
    ("Tile setter", 36.75, 30, 9.80),
    ("Tile finisher / helper", 24.40, 30, 6.40),
]
LABOR_UNIT = [  # task, unit, $/unit
    ("Install LVT plank, glue-down", "SF", 1.85),
    ("Install carpet tile", "SY", 6.75),
    ("Install rubber base 4\"", "LF", 1.10),
    ("Install porcelain tile 12x24 floor", "SF", 6.40),
    ("Floor prep / skim coat", "SF", 0.95),
]
LABOR_CREW_DAY = [  # crew, crew-day $, hours per day, members
    ("Tile crew (2 setters + 1 helper)", 1480.00, 8, "2 Tile setter + 1 Tile finisher / helper"),
    ("Resilient crew (1 journeyman + 1 apprentice)", 1120.00, 8, "1 journeyman + 1 apprentice"),
]


def money(v: float) -> str:
    return f"${v:,.2f}"


def expected():
    rows = [{"code": c, "name": d, "unit": u.lower(), "unit_cost": round(p, 2)} for _, c, d, u, p in FLOORING + TILE]
    return {
        "vendor": VENDOR,
        "materials": rows,
        "labor_hourly": [{"name": n, "base_wage": w, "burden_pct": b, "fringe": f} for n, w, b, f in LABOR_HOURLY],
        "labor_unit": [{"name": n, "unit": u.lower(), "unit_cost": p} for n, u, p in LABOR_UNIT],
        "labor_crew_day": [{"name": n, "day_rate": r, "hours_per_day": h, "hourly": round(r / h, 2)}
                           for n, r, h, _ in LABOR_CREW_DAY],
    }


# ── XLSX: title rows, merged two-row header, section rows, blank rows, formula subtotals, a grand total, several sheets
def xlsx():
    import openpyxl
    from openpyxl.styles import Font
    wb = openpyxl.Workbook()
    cover = wb.active
    cover.title = "Cover"
    cover["A1"] = VENDOR
    cover["A2"] = "2026 contractor price list — prices good through 12/31/2026"
    cover["A4"] = "Terms: Net 30. Freight prepaid over $2,500."

    def price_sheet(title, rows, *, unit_last):
        ws = wb.create_sheet(title)
        ws["A1"] = VENDOR
        ws["A1"].font = Font(bold=True, size=14)
        ws["A2"] = f"{title} — contractor net pricing"
        ws.merge_cells("A1:E1")
        # a two-row header: "Pricing" spans Price and U/M (or U/M and Price) above the real column names
        ws["A4"], ws["C4"] = "Product", "Pricing"
        ws.merge_cells("A4:B4")
        ws.merge_cells("C4:D4")
        heads = ["Item #", "Description", "Net Price", "U/M", "Notes"] if unit_last else ["Item #", "Description", "U/M", "Net Price", "Notes"]
        ws.append([])  # row 3 is blank in the sheet already; keep header at row 5
        for col, h in enumerate(heads, 1):
            ws.cell(row=5, column=col, value=h).font = Font(bold=True)
        r = 6
        section = None
        first = r
        for sec, code, desc, unit, price in rows:
            if sec != section:
                if section is not None:
                    ws.cell(row=r, column=2, value=f"Subtotal {section.title()}")
                    pcol = "C" if unit_last else "D"
                    ws.cell(row=r, column=3 if unit_last else 4, value=f"=SUM({pcol}{first}:{pcol}{r - 1})")
                    r += 2   # a blank row after each subtotal
                section = sec
                ws.cell(row=r, column=1, value=sec)   # a section banner row: one cell
                ws.cell(row=r, column=1).font = Font(bold=True)
                r += 1
                first = r
            values = [code, desc, round(price, 2), unit, ""] if unit_last else [code, desc, unit, round(price, 2), ""]
            for col, v in enumerate(values, 1):
                ws.cell(row=r, column=col, value=v if v != "" else None)
            ws.cell(row=r, column=3 if unit_last else 4).number_format = '"$"#,##0.00'
            r += 1
        ws.cell(row=r, column=2, value=f"Subtotal {section.title()}")
        pcol = "C" if unit_last else "D"
        ws.cell(row=r, column=3 if unit_last else 4, value=f"=SUM({pcol}{first}:{pcol}{r - 1})")
        r += 2
        ws.cell(row=r, column=2, value="GRAND TOTAL")
        ws.cell(row=r, column=3 if unit_last else 4, value=f"=SUM({pcol}6:{pcol}{r - 2})/2")
        ws.cell(row=r + 2, column=1, value="Prices subject to change without notice.")
        return ws

    price_sheet("Flooring", FLOORING, unit_last=True)       # the unit in an odd column: after the price
    price_sheet("Tile & Setting", TILE, unit_last=False)
    labor = wb.create_sheet("Labor rates")
    labor["A1"] = "Installer labor — 2026"
    labor.append([])
    labor.append(["Labor class", "Base wage ($/hr)", "Burden %", "Fringe ($/hr)"])
    for n, w, b, f in LABOR_HOURLY:
        labor.append([n, w, b / 100, f])
        labor.cell(row=labor.max_row, column=3).number_format = "0%"
        labor.cell(row=labor.max_row, column=2).number_format = '"$"#,##0.00'
    buf = io.BytesIO()
    wb.save(buf)
    return buf.getvalue()


def labor_xlsx():
    """Labor as a sub would send it: $/hr classes, installed $/unit and crew-day rates on three sheets."""
    import openpyxl
    wb = openpyxl.Workbook()
    hourly = wb.active
    hourly.title = "Hourly"
    hourly.append(["Craft", "Rate / hr", "Burden", "Fringe / hr"])
    for n, w, b, f in LABOR_HOURLY:
        hourly.append([n, money(w), f"{b}%", money(f)])
    unit = wb.create_sheet("Unit prices")
    unit.append(["Installed labor unit prices"])
    unit.append([])
    unit.append(["Task", "Labor $/Unit", "Per"])
    for n, u, p in LABOR_UNIT:
        unit.append([n, p, u])
    unit.append(["Total", "=SUM(B4:B8)", None])
    crew = wb.create_sheet("Crew day")
    crew.append(["Crew", "Day rate", "Hours / day", "Makeup"])
    for n, r, h, m in LABOR_CREW_DAY:
        crew.append([n, money(r), h, m])
    buf = io.BytesIO()
    wb.save(buf)
    return buf.getvalue()


def csv_text():
    lines = [f"{VENDOR}", "Price list effective 11/01/2026", "",
             "Item No.,Item Desc.,Net Price ($),U/M,Section"]
    section = None
    for sec, code, desc, unit, price in FLOORING:
        if section and sec != section:
            lines.append(f",Subtotal {section.title()},,,")
            lines.append(",,,,")
        section = sec
        d = f'"{desc}"' if ("," in desc or '"' in desc) else desc
        d = d.replace('4"', '4""') if '"' in desc else d
        if '"' in desc:
            d = '"' + desc.replace('"', '""') + '"'
        lines.append(f'{code},{d},"{money(price)}",{unit},{sec}')
    lines.append(f",Subtotal {section.title()},,,")
    lines.append(",GRAND TOTAL,\"$1,555.39\",,")
    lines.append("")
    lines.append("All prices FOB warehouse.")
    return ("\r\n".join(lines) + "\r\n").encode("utf-8")


def xls():
    import xlwt
    wb = xlwt.Workbook()
    ws = wb.add_sheet("Price List")
    ws.write(0, 0, VENDOR)
    ws.write(1, 0, "Contractor net prices")
    for c, h in enumerate(["Item #", "Description", "U/M", "Price"]):
        ws.write(3, c, h)
    money_style = xlwt.easyxf(num_format_str='"$"#,##0.00')
    r = 4
    for _, code, desc, unit, price in TILE:
        ws.write(r, 0, code)
        ws.write(r, 1, desc)
        ws.write(r, 2, unit)
        ws.write(r, 3, round(price, 2), money_style)
        r += 1
    ws.write(r + 1, 1, "Total")
    ws.write(r + 1, 3, xlwt.Formula(f"SUM(D5:D{r})"), money_style)
    buf = io.BytesIO()
    wb.save(buf)
    return buf.getvalue()


def _pdf_table(c, rows, x0, y0, widths, ruled=True, size=9):
    from reportlab.lib import colors
    h = 16
    y = y0
    for row in rows:
        x = x0
        for w, v in zip(widths, row):
            if ruled:
                c.setStrokeColor(colors.black)
                c.rect(x, y - h, w, h)
            c.setFont("Helvetica", size)
            c.drawString(x + 3, y - h + 4.5, str(v))
            x += w
        y -= h
    return y


def pdf_typed():
    from reportlab.lib.pagesizes import letter
    from reportlab.pdfgen import canvas
    buf = io.BytesIO()
    c = canvas.Canvas(buf, pagesize=letter)
    c.setFont("Helvetica-Bold", 14)
    c.drawString(54, 740, VENDOR)
    c.setFont("Helvetica", 10)
    c.drawString(54, 724, "Contractor price list — flooring and tile, effective 11/01/2026")
    rows = [["Item #", "Description", "U/M", "Price"]]
    for _, code, desc, unit, price in FLOORING + TILE:
        rows.append([code, desc, unit, money(price)])
    _pdf_table(c, rows, 54, 700, [80, 290, 50, 80])
    c.drawString(54, 60, "Prices subject to change. Freight not included.")
    c.showPage()
    c.save()
    return buf.getvalue()


def _quote_image(width=1275, height=1650):
    """A vendor quote as a phone photo / fax would arrive: black text on off-white, no text layer."""
    from PIL import Image, ImageDraw, ImageFont
    img = Image.new("RGB", (width, height), (250, 248, 242))
    d = ImageDraw.Draw(img)
    try:
        font = ImageFont.truetype("DejaVuSans.ttf", 26)
        bold = ImageFont.truetype("DejaVuSans-Bold.ttf", 34)
    except OSError:
        font = bold = ImageFont.load_default()
    d.text((80, 70), "Ridgeline Tile Distributors (fictional)", font=bold, fill=(20, 20, 20))
    d.text((80, 125), "QUOTE #Q-20417     Date: 11/12/2026     Valid 30 days", font=font, fill=(20, 20, 20))
    d.text((80, 165), "Job: Fictional Clinic Remodel", font=font, fill=(20, 20, 20))
    y = 240
    cols = [80, 300, 860, 990]
    for x, h in zip(cols, ["Item", "Description", "Unit", "Price"]):
        d.text((x, y), h, font=bold, fill=(0, 0, 0))
    d.line((80, y + 45, 1190, y + 45), fill=(0, 0, 0), width=2)
    y += 70
    for _, code, desc, unit, price in TILE:
        for x, v in zip(cols, [code, desc, unit, money(price)]):
            d.text((x, y), v, font=font, fill=(25, 25, 25))
        y += 52
    d.line((80, y + 5, 1190, y + 5), fill=(0, 0, 0), width=1)
    d.text((300, y + 25), "Quote total (material only)", font=font, fill=(25, 25, 25))
    d.text((990, y + 25), money(sum(p for *_, p in TILE)), font=font, fill=(25, 25, 25))
    d.text((80, y + 110), "Freight: FOB our dock. Tax not included.", font=font, fill=(25, 25, 25))
    return img


def png_quote():
    buf = io.BytesIO()
    _quote_image().save(buf, "PNG")
    return buf.getvalue()


def pdf_scanned():
    """The typed quote printed and scanned: one image per page, no text layer."""
    from reportlab.lib.pagesizes import letter
    from reportlab.lib.utils import ImageReader
    from reportlab.pdfgen import canvas
    img = _quote_image().convert("L")
    buf = io.BytesIO()
    c = canvas.Canvas(buf, pagesize=letter)
    c.drawImage(ImageReader(img), 0, 0, width=letter[0], height=letter[1])
    c.showPage()
    c.save()
    return buf.getvalue()


def pasted():
    """A quote pasted from an email body: no columns, one item per line, prices written several ways."""
    return (
        "Hi - pricing for the clinic job below, good for 30 days.\n"
        "\n"
        "RT-P-1224  Porcelain tile 12x24 matte ........ $4.85/sf\n"
        "RT-P-0636  Porcelain wall tile 6x36 - $6.10 per SF\n"
        "RT-TS-50   Polymer-modified thinset, 50 lb   $27.40 / bag\n"
        "RT-GR-25   Sanded grout, 25 lb   27.40 -> sorry, $22.15/bag\n"
        "RT-MEM-200 Crack isolation membrane, 200 SF roll  $1,460.00 ea roll\n"
        "\n"
        "Total material: $1,520.50\n"
        "Thanks!\n"
    )


def clean_xlsx():
    """The tile price list as a plain values-only workbook (a title row, no merges, no formulas): the source LibreOffice
    converts to .xlsb, .ods and .xlsm, the formats the audited legacy reader takes."""
    import openpyxl
    wb = openpyxl.Workbook()
    ws = wb.active
    ws.title = "Tile"
    ws.append([VENDOR + " - tile price list"])
    ws.append([])
    ws.append(["Item #", "Description", "U/M", "Price"])
    for _, code, desc, unit, price in TILE:
        ws.append([code, desc, unit, round(price, 2)])
    buf = io.BytesIO()
    wb.save(buf)
    return buf.getvalue()


def office_formats():
    """.ods / .xlsm through LibreOffice (soffice on PATH); skipped, with a note, where it is not installed."""
    import shutil
    import subprocess
    import tempfile
    soffice = shutil.which("soffice")
    if not soffice:
        print("soffice not found: .ods/.xlsm fixtures left as they are")
        return {}
    out = {}
    with tempfile.TemporaryDirectory() as folder:
        src = Path(folder) / "tile_pricelist_office.xlsx"
        src.write_bytes(clean_xlsx())
        # LibreOffice reads .xlsb but cannot write it: no .xlsb fixture is generated here
        for ext, filt in (("ods", "ods"),
                          ("xlsm", "xlsm:Calc MS Excel 2007 VBA XML")):
            subprocess.run([soffice, "--headless", f"-env:UserInstallation=file://{folder}/profile", "--convert-to",
                            filt, "--outdir", folder, str(src)], check=True, capture_output=True, timeout=120)
            out[f"tile_pricelist_office.{ext}"] = (Path(folder) / f"tile_pricelist_office.{ext}").read_bytes()
    return out


def main():
    files = {
        "supplier_pricelist_messy.xlsx": xlsx(),
        "installer_labor_rates.xlsx": labor_xlsx(),
        "supplier_pricelist_messy.csv": csv_text(),
        "tile_pricelist_legacy.xls": xls(),
        "pricelist_typed.pdf": pdf_typed(),
        "tile_quote_scanned.pdf": pdf_scanned(),
        "tile_quote_photo.png": png_quote(),
        "tile_quote_pasted.txt": pasted().encode("utf-8"),
        **office_formats(),
    }
    for name, data in files.items():
        (HERE / name).write_bytes(data)
    (HERE / "expected.json").write_text(json.dumps(expected(), indent=2) + "\n")
    print("\n".join(f"{n}: {len(d):,} bytes" for n, d in files.items()))


if __name__ == "__main__":
    main()
