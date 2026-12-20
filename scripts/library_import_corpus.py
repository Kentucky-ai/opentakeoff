#!/usr/bin/env python3
"""Generate the FICTIONAL multi-trade test corpus for the cost-library importer.

    python scripts/library_import_corpus.py <outdir>

Deterministic and re-runnable. Every file gets a ground-truth `<file>.truth.json`
next to it. All company names, people and prices are invented. `xlwt` is needed
only here, to write the legacy .xls (the app does not depend on it).
"""
from __future__ import annotations

import csv
import datetime as dt
import io
import json
import random
import sys
from pathlib import Path

import openpyxl
from openpyxl.styles import Alignment, Font, PatternFill
from reportlab.lib import colors
from reportlab.lib.pagesizes import letter
from reportlab.lib.styles import ParagraphStyle, getSampleStyleSheet
from reportlab.lib.units import inch
from reportlab.pdfgen import canvas as rl_canvas
from reportlab.lib.utils import ImageReader
from reportlab.platypus import (PageBreak, Paragraph, SimpleDocTemplate, Spacer,
                                Table, TableStyle)

FIXED = dt.datetime(2026, 3, 2, 8, 0, 0)
OUT = Path(sys.argv[1]) if len(sys.argv) > 1 else Path("backend/tests/fixtures/library_import")
OUT.mkdir(parents=True, exist_ok=True)
SUMMARY: dict[str, int] = {}


def money(x, d=2):
    return f"${x:,.{d}f}"


def it(name, unit, cost, trade, cat="material", **kw):
    d = {"name": name, "unit": unit, "unit_cost": None if cost is None else round(cost, 5),
         "trade": trade, "category": cat}
    d.update({k: v for k, v in kw.items() if v is not None})
    return d


def truth(fname, kind, items, **extra):
    d = {"kind": kind, "items": items}
    d.update(extra)
    (OUT / (fname + ".truth.json")).write_text(json.dumps(d, indent=2, ensure_ascii=False) + "\n")
    SUMMARY[fname] = len(items)


def save_wb(wb, fname):
    wb.properties.created = FIXED
    wb.properties.modified = FIXED
    wb.properties.creator = "estimating"
    wb.save(OUT / fname)


BOLD = Font(bold=True)
HFILL = PatternFill("solid", fgColor="D9D9D9")

# ---------------------------------------------------------------- 1 drywall
def drywall():
    co = "Ridgeline Drywall Supply"
    rows = [
        ("SEC", "METAL FRAMING"),
        ("FR-3620-10", "3-5/8\" 20ga MTL STUD 10'", "EA", 5.12, 0.85, "3%"),
        ("FR-3620-12", "3-5/8\" 20ga MTL STUD 12'", "EA", 6.15, 0.95, "3%"),
        ("FR-3620-14", "3-5/8\" 20ga MTL STUD 14'", "EA", 7.18, 1.05, "3%"),
        ("FR-6020-10", "6\" 20ga MTL STUD 10'", "EA", 6.88, 1.00, "3%"),
        ("FR-25G-10", "2-1/2\" 25ga MTL STUD 10'", "EA", 3.34, 0.65, "3%"),
        ("FR-3620-TRK", "3-5/8\" 20ga MTL TRK 10'", "EA", 4.76, 0.70, "2%"),
        ("FR-6020-TRK", "6\" 20ga MTL TRK 10'", "EA", 6.42, 0.80, "2%"),
        ("FR-DTRK", "DEFLECTION TRK 3-5/8\" 10'", "EA", 9.85, 1.40, "2%"),
        ("FR-HAT", "7/8\" HAT CHANNEL 12'", "EA", 3.92, 0.70, "2%"),
        ("FR-CRC", "1-1/2\" CRC 16ga 12'", "EA", 4.15, 0.75, "2%"),
        ("FR-HW12", "HANGER WIRE 12ga 12' (BNDL 100)", "BX", 38.40, None, ""),
        ("FR-SCR-F", "#6 x 1-5/8\" FINE DRYWALL SCR 5#", "BX", 21.50, None, ""),
        ("FR-SCR-M", "#8 x 1/2\" PAN HD SELF-DRILL 1M", "BX", 14.75, None, ""),
        ("SUB", "Subtotal - framing list (material)"),
        ("SEC", "GYPSUM BOARD"),
        ("GB-58X-412", "5/8\" TYPE X GWB 4x12", "SHT", 17.85, 9.60, "10%"),
        ("GB-58X-48", "5/8\" TYPE X GWB 4x8", "SHT", 11.90, 6.40, "10%"),
        ("GB-12R-48", "1/2\" REG GWB 4x8", "SHT", 9.35, 5.80, "10%"),
        ("GB-12R-412", "1/2\" REG GWB 4x12", "SHT", 13.95, 8.10, "10%"),
        ("GB-58C-412", "5/8\" TYPE C GWB 4x12", "SHT", 19.40, 9.90, "10%"),
        ("GB-58MR-48", "5/8\" MR GWB (GREEN) 4x8", "SHT", 14.30, 6.60, "10%"),
        ("GB-CB-35", "1/2\" CEMENT BD 3x5", "SHT", 24.80, 11.50, "5%"),
        ("GB-DG-48", "5/8\" GLASS MAT SHTG 4x8", "SHT", 27.60, 12.40, "5%"),
        ("GB-58X-MSF", "5/8\" TYPE X GWB (BULK/MSF)", "MSF", 1425.00, 640.00, "10%"),
        ("SEC", "ACCESSORIES / FINISHING"),
        ("AC-JB12", "J-BEAD 1/2\" 10'", "EA", 1.95, 0.55, "5%"),
        ("AC-LB12", "L-BEAD 1/2\" 10'", "EA", 1.85, 0.55, "5%"),
        ("AC-CB114", "CORNERBEAD 1-1/4\" 10'", "EA", 1.45, 0.50, "5%"),
        ("AC-CJ093", "CONTROL JOINT #093 10'", "EA", 2.90, 0.65, "5%"),
        ("AC-JC45", "JOINT COMPOUND AP 4.5 GAL", "EA", 16.75, None, ""),
        ("AC-PT500", "PAPER TAPE 500'", "RL", 6.20, None, ""),
        ("AC-MT300", "MESH TAPE 300'", "RL", 5.35, None, ""),
        ("AC-SEAL", "ACOUSTICAL SEALANT 28oz", "EA", 7.60, 0.40, ""),
        ("TF-L2", "TAPE & FINISH L2", "SF", 0.08, 0.44, ""),
        ("TF-L4", "TAPE & FINISH L4", "SF", 0.14, 0.82, ""),
        ("TF-L5", "TAPE & FINISH L5", "SF", 0.21, 1.35, ""),
        ("SEC", "CEILINGS"),
        ("CL-F24", "ACT 2x4 FISSURED 5/8\"", "SF", 1.38, 0.55, "5%"),
        ("CL-T22", "ACT 2x2 TEGULAR 5/8\"", "SF", 2.45, 0.70, "5%"),
        ("CL-F24BX", "ACT 2x4 FISSURED (CTN 10)", "BX", 52.30, None, ""),
        ("CL-MT", "GRID MAIN TEE 15/16\" 12'", "EA", 4.18, 0.80, "3%"),
        ("CL-XT4", "GRID CROSS TEE 4'", "EA", 1.22, 0.35, "3%"),
        ("CL-XT2", "GRID CROSS TEE 2'", "EA", 0.98, 0.30, "3%"),
        ("CL-WA", "WALL ANGLE 7/8\" 10'", "EA", 1.64, 0.45, "3%"),
        ("CL-INS", "R-13 BATT 3-1/2\" UNFACED", "SF", 0.62, 0.28, "5%"),
    ]
    wb = openpyxl.Workbook()
    ws = wb.active
    ws.title = "Price List"
    ws["A1"] = co
    ws["A1"].font = Font(bold=True, size=14)
    ws.merge_cells("A1:F1")
    ws["A2"] = "Price list effective 3/1/2026"
    ws.merge_cells("A2:F2")
    ws["A3"] = None
    hdr = ["Item #", "Description", "U/M", "Mat'l $", "Labor $", "Waste"]
    for c, h in enumerate(hdr, 1):
        cell = ws.cell(5, c, h)
        cell.font = BOLD
        cell.fill = HFILL
    r = 6
    items = []
    mat_cells = []
    for row in rows:
        if row[0] == "SEC":
            ws.cell(r, 1, row[1]).font = BOLD
            ws.merge_cells(start_row=r, start_column=1, end_row=r, end_column=6)
        elif row[0] == "SUB":
            ws.cell(r, 2, row[1]).font = Font(italic=True)
            ws.cell(r, 4, f"=SUM(D{mat_cells[0]}:D{mat_cells[-1]})")
            ws.cell(r, 4).number_format = '"$"#,##0.00'
        else:
            code, desc, um, mat, lab, waste = row
            ws.cell(r, 1, code)
            ws.cell(r, 2, desc)
            ws.cell(r, 3, um)
            ws.cell(r, 4, mat).number_format = '"$"#,##0.00'
            if lab is not None:
                ws.cell(r, 5, lab).number_format = '"$"#,##0.00'
            ws.cell(r, 6, waste or None)
            mat_cells.append(r)
            unit = "MSF" if um == "MSF" else um
            items.append(it(desc, unit, mat, "09", "material", vendor=co, date="2026-03-01", code=code,
                            waste=waste or None))
            if lab:
                items.append(it(desc + " - labor", unit, lab, "09", "labor", vendor=co, date="2026-03-01",
                                code=code + "-L"))
        r += 1
    ws.cell(r + 1, 1, "Prices subject to change without notice. Labor = installed labor only.")
    ws.column_dimensions["B"].width = 42
    save_wb(wb, "drywall_framing_prices.xlsx")
    truth("drywall_framing_prices.xlsx", "price_sheet", items, company_name=co, date="2026-03-01",
          notes="Labor $ column becomes separate '<name> - labor' items; subtotal row and section rows are not items.")


# ---------------------------------------------------------------- 2 multi-trade
def multi_trade():
    wb = openpyxl.Workbook()
    c = wb.active
    c.title = "Cover"
    c["A1"] = "Harbor Interiors Estimating - Master Price Book (FICTIONAL)"
    c["A1"].font = Font(bold=True, size=14)
    c.merge_cells("A1:E1")
    notes = ["Prices are material only unless marked (installed).", "Updated by J. Estimator 2026-02-10.",
             "Carpet sold per SY, rest per SF unless noted.", "TBD = waiting on quote; call = call rep for price."]
    for i, n in enumerate(notes, 3):
        c.cell(i, 1, n)
    items = []

    def add(name, unit, price, trade, cat="material", note=None, raw=None):
        items.append(it(name, unit, price, trade, cat, note=note))

    # Flooring: header on row 3
    f = wb.create_sheet("Flooring")
    f["A1"] = "FLOORING - 2026 PRICING"
    f["A1"].font = BOLD
    hdr = ["Product", "Unit", "Price", "Notes"]
    for ci, h in enumerate(hdr, 1):
        f.cell(3, ci, h).font = BOLD
    flo = [
        ("LVT 20mil 7x48 plank", "SF", 3.65, "$3.65", "09", "material"),
        ("VCT 12x12 1/8\" std", "SF", 1.85, 1.85, "09", "material"),
        ("Carpet tile 24x24 commercial", "SF", 3.20, 3.20, "09", "material"),
        ("Carpet broadloom 26oz", "SY", 24.50, 24.50, "09", "material"),
        ("Carpet pad 8lb", "SY", 4.35, "$4.35", "09", "material"),
        ("Sheet vinyl 2mm", "SY", 19.80, 19.80, "09", "material"),
        ("Rubber base 4\" coved", "LF", 1.62, 1.62, "09", "material"),
        ("Rubber base 6\" coved", "LF", 2.10, 2.10, "09", "material"),
        ("Transition strip, aluminum", "EA", 14.75, "$14.75", "09", "material"),
        ("Flooring adhesive 4 gal", "GAL", 38.00, 38.0, "09", "material"),
        ("Self-leveling underlayment", "SF", 1.90, "$1.90", "09", "material"),
        ("Entry matting system (pkg)", "EA", 1234.50, "$1,234.50", "09", "material"),
        ("Porcelain tile 12x24", "SF", None, "TBD", "09", "material"),
    ]
    for i, (n, u, p, cellv, t, cat) in enumerate(flo, 4):
        f.cell(i, 1, n)
        f.cell(i, 2, u)
        f.cell(i, 3, cellv)
        if cellv == "TBD":
            f.cell(i, 4, "waiting on rep")
        add(n, u, p, t, cat, note="TBD" if p is None else None)
    # Paint: header row 1
    p = wb.create_sheet("Paint")
    for ci, h in enumerate(["Item", "Per", "$"], 1):
        p.cell(1, ci, h).font = BOLD
    paint = [
        ("Interior wall paint, 2 coats (installed)", "SF", 0.42, "subcontract"),
        ("Ceiling paint, flat (installed)", "SF", 0.52, "subcontract"),
        ("PVA primer (installed)", "SF", 0.18, "subcontract"),
        ("Epoxy paint 2 coat (installed)", "SF", 1.35, "subcontract"),
        ("Eggshell latex", "GAL", 38.50, "material"),
        ("Semi-gloss latex", "GAL", 44.75, "material"),
        ("Ceiling flat white", "GAL", 29.90, "material"),
        ("Caulk, paintable", "EA", 4.20, "material"),
    ]
    for i, (n, u, pr, cat) in enumerate(paint, 2):
        p.cell(i, 1, n)
        p.cell(i, 2, "per " + u)
        p.cell(i, 3, f"${pr:,.2f}" if i % 2 else pr)
        add(n, u, pr, "09", cat)
    # Doors-HW: header row 2
    d = wb.create_sheet("Doors-HW")
    d["A1"] = "DOORS / FRAMES / HARDWARE"
    for ci, h in enumerate(["Description", "UOM", "Cost Ea", "Mfr"], 1):
        d.cell(2, ci, h).font = BOLD
    dh = [
        ("HM frame 3070 16ga welded", "EA", 168.00, "$168.00"),
        ("HM frame 6070 16ga welded pair", "EA", 214.00, 214.0),
        ("SC wood door 3070 birch", "EA", 245.00, "$245.00"),
        ("Hinge 4.5x4.5 US26D (pr)", "PR", 18.50, 18.5),
        ("Lever lockset Grade 2 storeroom", "EA", 142.00, "$142.00"),
        ("Surface closer, adj. size", "EA", 96.50, 96.5),
        ("Wall stop", "EA", 7.80, "$7.80"),
        ("Kickplate 10x34 SS", "EA", 31.00, 31.0),
        ("Rim panic device", "EA", 412.00, "$412.00"),
        ("Electric strike 24VDC", "EA", None, "call"),
    ]
    for i, (n, u, pr, cellv) in enumerate(dh, 3):
        d.cell(i, 1, n)
        d.cell(i, 2, u)
        d.cell(i, 3, cellv)
        d.cell(i, 4, "n/a")
        add(n, u, pr, "08", note="call for price" if pr is None else None)
    save_wb(wb, "multi_trade_master.xlsx")
    truth("multi_trade_master.xlsx", "price_sheet", items, company_name="Harbor Interiors Estimating",
          date="2026-02-10", notes="Items with unit_cost null are 'TBD'/'call' text prices; importer should flag, not guess.")


# ---------------------------------------------------------------- 3 legacy xls
def electrical_xls():
    import xlwt
    rows = [
        ("EMT-050", "EMT CONDUIT 1/2\" 10' STICKS", "C", 78.50, "LF", 100),
        ("EMT-075", "EMT CONDUIT 3/4\" 10' STICKS", "C", 112.00, "LF", 100),
        ("EMT-100", "EMT CONDUIT 1\" 10' STICKS", "C", 168.00, "LF", 100),
        ("EMTC-050", "EMT CONN 1/2\" SET SCREW", "C", 62.00, "EA", 100),
        ("EMTK-050", "EMT COUPLING 1/2\" SET SCREW", "C", 58.00, "EA", 100),
        ("STR-050", "1-HOLE STRAP 1/2\" EMT", "C", 21.50, "EA", 100),
        ("MC-122", "MC CABLE 12/2 SOLID AL ARMOR", "C", 189.00, "LF", 100),
        ("MC-123", "MC CABLE 12/3 SOLID AL ARMOR", "C", 262.00, "LF", 100),
        ("MC-102", "MC CABLE 10/2 SOLID AL ARMOR", "C", 295.00, "LF", 100),
        ("THHN-12S", "THHN #12 SOLID BLACK 500' REEL", "M", 148.00, "LF", 1000),
        ("THHN-10S", "THHN #10 SOLID BLACK 500' REEL", "M", 232.00, "LF", 1000),
        ("THHN-8", "THHN #8 STRANDED BLACK", "M", 355.00, "LF", 1000),
        ("THHN-6", "THHN #6 STRANDED BLACK", "M", 540.00, "LF", 1000),
        ("WN-22", "WIRE NUT YELLOW (BAG 100)", "EA", 6.85, "EA", 1),
        ("BX-4S", "4\" SQ BOX 1-1/2\" DEEP", "EA", 1.45, "EA", 1),
        ("PR-4S", "4\" SQ PLASTER RING 5/8\" RAISE", "EA", 1.10, "EA", 1),
        ("BX-1900", "1900 BOX 1-GANG HANDY", "EA", 0.98, "EA", 1),
        ("RC-20", "RECEPT 20A DUPLEX SPEC GRADE", "EA", 2.85, "EA", 1),
        ("RC-GFI", "RECEPT 20A GFCI SPEC GRADE", "EA", 19.60, "EA", 1),
        ("SW-1P", "SWITCH 20A 1P SPEC GRADE", "EA", 3.10, "EA", 1),
        ("SW-3W", "SWITCH 20A 3-WAY SPEC GRADE", "EA", 4.60, "EA", 1),
        ("WP-DEC", "WALLPLATE DECORATOR 1G", "EA", 0.55, "EA", 1),
        ("LED-24T", "2x4 LED TROFFER 40W 4000K", "EA", 68.50, "EA", 1),
        ("LED-22T", "2x2 LED TROFFER 30W 4000K", "EA", 74.00, "EA", 1),
        ("LED-4ST", "4' LED STRIP 4000K 3200LM", "EA", 41.25, "EA", 1),
        ("EXIT-LED", "EXIT SIGN LED RED/BATT", "EA", 38.90, "EA", 1),
        ("BRK-1P20", "BREAKER 1P 20A BOLT-ON", "EA", 11.40, "EA", 1),
        ("PNL-42", "PANELBOARD 42CKT 225A MLO", "EA", 412.00, "EA", 1),
    ]
    wb = xlwt.Workbook()
    ws = wb.add_sheet("Price Book")
    for c, h in enumerate(["Cat No", "Desc", "UOM", "Price"]):
        ws.write(0, c, h, xlwt.easyxf("font: bold on"))
    items = []
    for r, (cat, desc, uom, price, base, per) in enumerate(rows, 1):
        ws.write(r, 0, cat)
        ws.write(r, 1, desc)
        ws.write(r, 2, uom)
        ws.write(r, 3, price)
        items.append(it(desc, base, price / per, "26", "material", code=cat, vendor="Amberlight Electrical Supply",
                        source_unit=uom, source_price=price, price_per=per if per > 1 else None))
    wb.save(str(OUT / "electrical_prices_legacy.xls"))
    truth("electrical_prices_legacy.xls", "price_sheet", items, company_name="Amberlight Electrical Supply",
          notes="UOM C = per 100, M = per 1000; truth unit_cost is per single LF/EA (price / per).")


# ---------------------------------------------------------------- 4 plumbing_hvac.csv
def plumbing_hvac():
    rows = [
        ("PX-12", "PEX-A tubing 1/2\" coil, 300'", "LF", 0.62, "22"),
        ("PX-34", "PEX-A tubing 3/4\" coil, 300'", "LF", 1.05, "22"),
        ("CU-L-34", "Copper tube type L 3/4\", hard", "LF", 6.85, "22"),
        ("CU-L-1", "Copper tube type L 1\", hard", "LF", 10.40, "22"),
        ("CU-L-2", "Copper tube type L 2\", hard", "LF", 24.75, "22"),
        ("CU-EL-34", "Copper 90 elbow 3/4\", wrought", "EA", 2.35, "22"),
        ("PVC-DWV-2", "PVC DWV pipe 2\" sch 40, 10'", "LF", 2.10, "22"),
        ("PVC-DWV-3", "PVC DWV pipe 3\" sch 40, 10'", "LF", 3.45, "22"),
        ("PVC-DWV-4", "PVC DWV pipe 4\" sch 40, 10'", "LF", 5.20, "22"),
        ("PVC-EL-4", "PVC DWV 4\" 90 elbow", "EA", 6.90, "22"),
        ("WH-50E", "Water heater, 50 gal electric, commercial", "EA", 1895.00, "22"),
        ("WC-FT", "Water closet, floor mount flush valve, ADA", "EA", 412.00, "22"),
        ("LAV-WM", "Lavatory, wall hung, vitreous china", "EA", 268.00, "22"),
        ("FD-3", "Floor drain 3\" cast iron, round strainer", "EA", 184.00, "22"),
        ("RTU-5T", "Rooftop unit 5 ton, gas/electric, 460V", "EA", 11250.00, "23"),
        ("RTU-TON", "Packaged RTU budget price", "TON", 2480.00, "23"),
        ("VAV-8", "VAV box 8\" inlet, single duct, DDC", "EA", 985.00, "23"),
        ("VAV-12", "VAV box 12\" inlet w/ hot water coil", "EA", 1420.00, "23"),
        ("FLX-6", "Flex duct 6\" insulated R-6, 25'", "LF", 3.10, "23"),
        ("FLX-8", "Flex duct 8\" insulated R-6, 25'", "LF", 3.85, "23"),
        ("SM-DUCT", "Galv. rectangular duct, fabricated", "LB", 4.65, "23"),
        ("DIFF-24", "Supply diffuser 24x24 lay-in, steel", "EA", 62.00, "23"),
        ("TSTAT", "Programmable thermostat, BACnet", "EA", 148.00, "23"),
        ("CHW-ST", "Split system cooling, 3 ton, heat pump", "TON", 2150.00, "23"),
    ]
    items = []
    with open(OUT / "plumbing_hvac.csv", "w", newline="") as fh:
        fh.write("Harbor Mechanical LLC - Plumbing & HVAC budget prices\n")
        fh.write("Rev. 2026-02 ; prices are delivered, before tax ; contact the office, 555-0142\n")
        w = csv.writer(fh, quoting=csv.QUOTE_MINIMAL)
        w.writerow(["Item", "Description", "Unit", "Price", "Division"])
        for code, desc, unit, price, div in rows:
            w.writerow([code, desc, unit, money(price), "Plumbing" if div == "22" else "HVAC"])
            items.append(it(desc, unit, price, div, "material", code=code, vendor="Harbor Mechanical LLC"))
    truth("plumbing_hvac.csv", "price_sheet", items, company_name="Harbor Mechanical LLC", date="2026-02-01",
          notes="Two preamble lines before the header; descriptions contain commas (quoted); prices like $11,250.00.")


# ---------------------------------------------------------------- 5 concrete/masonry/sitework
def concrete():
    rows = [
        ("C-3000", "Ready-mix concrete 3000 psi", "CY", 148.00, "03"),
        ("C-4000", "Ready-mix concrete 4000 psi", "CY", 158.50, "03"),
        ("C-5000", "Ready-mix concrete 5000 psi", "CY", 171.00, "03"),
        ("RB-4-LB", "Rebar #4 Gr60 stock lengths", "LB", 0.78, "03"),
        ("RB-5-LB", "Rebar #5 Gr60 stock lengths", "LB", 0.76, "03"),
        ("RB-4-LF", "Rebar #4 placed, per LF (0.668 lb/ft)", "LF", 0.52, "03"),
        ("RB-5-LF", "Rebar #5 placed, per LF (1.043 lb/ft)", "LF", 0.81, "03"),
        ("WWF", "Welded wire fabric 6x6 W2.9", "SF", 0.34, "03"),
        ("FRM-W", "Wall formwork, 8' high, 3 uses", "SF", 3.85, "03"),
        ("VB-10", "Vapor barrier 10 mil", "SF", 0.18, "03"),
        ("CMU-8", "CMU 8\" standard 8x8x16", "EA", 2.38, "04"),
        ("CMU-8SF", "CMU 8\" wall, laid complete", "SF", 14.90, "04"),
        ("CMU-12", "CMU 12\" standard 12x8x16", "EA", 3.45, "04"),
        ("MORT", "Mortar mix type S, 80 lb bag", "EA", 11.25, "04"),
        ("GROUT", "Grout, coarse, delivered", "CY", 205.00, "04"),
        ("ASPH-SY", "Asphalt paving 2\" surface course, in place", "SY", 22.50, "32"),
        ("ASPH-T", "Hot mix asphalt, delivered", "TON", 96.00, "32"),
        ("BASE-6", "Aggregate base 6\" compacted", "SY", 7.10, "32"),
        ("STONE", "Crushed stone #57, delivered", "TON", 28.50, "31"),
        ("EXC", "Excavation, machine, common soil", "CY", 9.75, "31"),
        ("BKFL", "Backfill & compact, imported", "CY", 14.20, "31"),
        ("TRN-24", "Trenching 24\" wide x 4' deep", "LF", 18.50, "31"),
        ("TRN-36", "Trenching 36\" wide x 6' deep", "LF", 31.00, "31"),
        ("CURB", "Curb & gutter, 24\" machine-formed", "LF", 34.00, "32"),
        ("WALK", "Sidewalk 4\" w/ base", "SF", 7.20, "32"),
        ("STM-12", "12\" HDPE storm pipe, installed", "LF", 31.50, "33"),
        ("MH-48", "Precast manhole 48\" dia. w/ frame", "EA", 3450.00, "33"),
        ("HAUL", "Haul-off, spoil, 10 mi", "TON", 14.80, "31"),
    ]
    items = []
    with open(OUT / "concrete_masonry_sitework.csv", "w", newline="") as fh:
        w = csv.writer(fh)
        w.writerow(["Code", "Item", "UOM", "Unit Cost", "Notes"])
        for i, (code, desc, uom, price, div) in enumerate(rows):
            note = "installed" if "installed" in desc or "in place" in desc else ("delivered" if "delivered" in desc else "")
            w.writerow([code, desc, uom, f"{price:.2f}", note])
            cat = "subcontract" if note == "installed" or "laid" in desc or "placed" in desc else "material"
            items.append(it(desc, uom, price, div, cat, code=code, vendor="Stonebridge Materials Co"))
            if i == 9:
                w.writerow([])
                w.writerow(["", "--- MASONRY ---", "", "", ""])
        w.writerow(["", "All prices FOB yard unless noted. Fuel surcharge may apply.", "", "", ""])
    truth("concrete_masonry_sitework.csv", "price_sheet", items, company_name="Stonebridge Materials Co",
          date="2026-02-15", notes="Blank row and divider row mid-file; trailing footer note row; same material priced per LB and per LF.")


# ---------------------------------------------------------------- PDF helpers
def pdf_styles():
    ss = getSampleStyleSheet()
    return ss, ParagraphStyle("small", parent=ss["Normal"], fontSize=8.5, leading=11)


def tbl(data, widths, header=True, align_right=()):
    t = Table(data, colWidths=widths, repeatRows=1 if header else 0)
    st = [("FONTSIZE", (0, 0), (-1, -1), 8.5), ("GRID", (0, 0), (-1, -1), 0.4, colors.grey),
          ("VALIGN", (0, 0), (-1, -1), "TOP")]
    if header:
        st += [("BACKGROUND", (0, 0), (-1, 0), colors.lightgrey), ("FONTNAME", (0, 0), (-1, 0), "Helvetica-Bold")]
    for c in align_right:
        st.append(("ALIGN", (c, 0), (c, -1), "RIGHT"))
    t.setStyle(TableStyle(st))
    return t


def make_doc(path, onpage, title):
    return SimpleDocTemplate(str(path), pagesize=letter, leftMargin=0.8 * inch, rightMargin=0.8 * inch,
                             topMargin=1.35 * inch, bottomMargin=0.8 * inch, invariant=1, title=title,
                             author="fictional")


# ---------------------------------------------------------------- 6 bid A (typed pdf)
def bid_a():
    co = "Cedarbrook Interiors Inc."
    gc = "Granite Peak Builders"
    proj = "Alder Street Medical Office TI"
    sched = [  # name, qty, unit, price, material share, trade, cat
        ("3-5/8\" 20ga metal stud framing, 9' walls", 12400, "SF", 3.45, .38),
        ("5/8\" Type X gypsum board, both sides, hang", 24800, "SF", 1.12, .55),
        ("Tape & finish Level 4", 24800, "SF", 0.98, .30),
        ("R-11 acoustical batt insulation", 12400, "SF", 0.82, .60),
        ("ACT 2x4 fissured ceiling with grid", 8600, "SF", 4.65, .62),
        ("Corner bead and trim accessories", 1850, "LF", 2.10, .55),
        ("Install owner-furnished HM door frames", 36, "EA", 118.00, 0.0),
        ("Fire caulk at rated penetrations", 140, "EA", 22.50, .25),
    ]
    sub = sum(q * p for _, q, _, p, _ in sched)
    mat = sum(q * p * s for _, q, _, p, s in sched)
    oh = round(sub * .10, 2)
    pr = round((sub + oh) * .08, 2)
    bond = round((sub + oh + pr) * .015, 2)
    tax = round(mat * .07, 2)
    total = round(sub + oh + pr + bond + tax, 2)
    ss, small = pdf_styles()

    def onpage(c, d):
        c.saveState()
        c.setFont("Helvetica-Bold", 16)
        c.drawString(0.8 * inch, 10.35 * inch, co)
        c.setFont("Helvetica", 9)
        c.drawString(0.8 * inch, 10.15 * inch, "4410 Millrace Road, Suite 12 - Fairhaven - Tel 555-0171 - bids@cedarbrook-interiors.example")
        c.line(0.8 * inch, 10.05 * inch, 7.7 * inch, 10.05 * inch)
        c.setFont("Helvetica", 8)
        c.drawRightString(7.7 * inch, 0.5 * inch, f"Page {d.page} of 3")
        c.restoreState()

    st = []
    H = ss["Heading2"]
    st += [Paragraph("BID PROPOSAL", ss["Title"]),
           Paragraph(f"Date: November 18, 2026<br/>To: {gc}, Attn: Estimating<br/>Project: {proj}<br/>Bid No.: CI-26-0418", ss["Normal"]),
           Spacer(1, 10), Paragraph("Scope of Work", H),
           Paragraph("Cedarbrook Interiors Inc. proposes to furnish labor, material and equipment for the following work, per drawings dated 10/22/2026 and Addendum 1.", ss["Normal"]),
           Spacer(1, 6), Paragraph("<b>Division 09 - Metal Framing and Gypsum Board.</b> Furnish and install 3-5/8\" 20ga metal studs and track at partitions to deck, 5/8\" Type X gypsum board both sides, Level 4 finish, acoustical insulation at rated and sound partitions, accessories.", ss["Normal"]),
           Spacer(1, 6), Paragraph("<b>Division 09 - Acoustical Ceilings.</b> Furnish and install 2x4 fissured lay-in tile on 15/16\" exposed grid, seismic clips and perimeter angle.", ss["Normal"]),
           Spacer(1, 6), Paragraph("<b>Division 08 - Door Frames.</b> Install owner-furnished hollow metal frames only. Frames and hardware by others.", ss["Normal"]),
           Spacer(1, 6), Paragraph("<b>Division 07 - Firestopping.</b> Fire caulk at rated drywall penetrations only.", ss["Normal"]),
           PageBreak(), Paragraph("Priced Schedule", H)]
    data = [["Item", "Description", "Qty", "Unit", "Unit Price", "Total"]]
    for i, (n, q, u, p, s) in enumerate(sched, 1):
        data.append([str(i), Paragraph(n, small), f"{q:,}", u, money(p), money(q * p)])
    st.append(tbl(data, [0.4 * inch, 2.9 * inch, 0.7 * inch, 0.5 * inch, 0.9 * inch, 1.1 * inch], align_right=(2, 4, 5)))
    st += [Spacer(1, 10), Paragraph("Labor Rates (time and material / change orders)", H)]
    st.append(tbl([["Classification", "Rate"], ["Carpenter", "$68.50/hr"], ["Taper", "$64.00/hr"], ["Laborer", "$42.00/hr"]],
                  [2.5 * inch, 1.5 * inch], align_right=(1,)))
    st += [Spacer(1, 10), Paragraph("Bid Summary", H)]
    summ = [["Subtotal", money(sub)], ["Overhead 10%", money(oh)], ["Profit 8%", money(pr)],
            ["Bond 1.5%", money(bond)], [f"Sales tax 7% on material ({money(mat)})", money(tax)], ["TOTAL BID", money(total)]]
    t = tbl(summ, [4.0 * inch, 1.6 * inch], header=False, align_right=(1,))
    t.setStyle(TableStyle([("FONTNAME", (0, -1), (-1, -1), "Helvetica-Bold")]))
    st += [t, PageBreak()]
    incl = ["All labor, material and equipment for the scope above", "Submittals, shop drawings and as-builts for framing",
            "One mobilization; daily cleanup of our debris", "Scaffolding up to 10' working height",
            "Layout from GC control lines"]
    excl = ["Painting and wall coverings", "Plaster, shaft-wall systems and lead-lined board",
            "Demolition and patching of existing construction", "Overtime or night work",
            "Permits, fees and special inspections", "Hollow metal frames and door hardware (install only)"]
    qual = ["Pricing based on single continuous mobilization and clear access to all areas.",
            "Ceiling grid by others where specified as accessible-type; none assumed.",
            "Material escalation after 30 days is subject to adjustment."]
    st.append(Paragraph("Inclusions", H))
    st += [Paragraph("&bull; " + x, ss["Normal"]) for x in incl]
    st.append(Paragraph("Exclusions", H))
    st += [Paragraph("&bull; " + x, ss["Normal"]) for x in excl]
    st.append(Paragraph("Qualifications", H))
    st += [Paragraph("&bull; " + x, ss["Normal"]) for x in qual]
    st += [Paragraph("Terms and Acceptance", H),
           Paragraph("This proposal is valid 30 days from the date above. Payment terms: net 30 from approved pay application, 5% retainage. Cedarbrook Interiors Inc. will execute a standard subcontract.", ss["Normal"]),
           Spacer(1, 30), Paragraph("Respectfully submitted,<br/><br/>______________________________<br/>Dana Whitlock, Estimator (fictional)<br/>Cedarbrook Interiors Inc.", ss["Normal"])]
    make_doc(OUT / "past_bid_interiors_A.pdf", onpage, "Bid proposal").build(st, onFirstPage=onpage, onLaterPages=onpage)
    items = [it(n, u, p, "09" if "door" not in n.lower() and "caulk" not in n.lower() else ("08" if "door" in n.lower() else "07"),
                "subcontract", date="2026-11-18") for n, q, u, p, s in sched]
    truth("past_bid_interiors_A.pdf", "bid", items,
          markups={"overhead_pct": 10, "profit_pct": 8, "bond_pct": 1.5, "tax_pct": 7, "contingency_pct": None},
          markup_notes="tax applies to material portion only; profit applied on subtotal+overhead; bond on subtotal+OH+profit",
          labor_rates=[{"name": "Carpenter", "rate": 68.5}, {"name": "Taper", "rate": 64.0}, {"name": "Laborer", "rate": 42.0}],
          inclusions=incl, exclusions=excl, qualifications=qual, terms="valid 30 days; net 30; 5% retainage",
          proposal_sections=["Scope of Work", "Priced Schedule", "Labor Rates (time and material / change orders)", "Bid Summary",
                             "Inclusions", "Exclusions", "Qualifications", "Terms and Acceptance"],
          summary={"subtotal": round(sub, 2), "overhead": oh, "profit": pr, "bond": bond, "material": round(mat, 2), "tax": tax, "total": total},
          company_name=co, client="Granite Peak Builders", project=proj, date="2026-11-18", valid_through="2026-12-18")


# ---------------------------------------------------------------- 7 bid B (docx)
def bid_b():
    import docx
    from docx.shared import Pt
    co = "Tallgrass Mechanical Services"
    d = docx.Document()
    d.core_properties.created = FIXED
    d.core_properties.modified = FIXED
    d.core_properties.author = "fictional"
    d.core_properties.last_modified_by = "fictional"
    d.add_heading(co, 0)
    d.add_paragraph("Sheet Metal - Piping - Controls | 902 Quarry Lane, Fairhaven | 555-0188")
    d.add_paragraph("December 3, 2026")
    d.add_paragraph("Birchfield Construction Group\nRe: Lakeshore Community Library - HVAC")
    d.add_heading("Introduction", 1)
    d.add_paragraph("Thank you for the opportunity to quote the mechanical work for this project. We have reviewed the "
                    "mechanical drawings M-001 through M-304 and Addenda 1 and 2 and offer the pricing below. Our "
                    "approach is a packaged rooftop system with single-duct VAV zoning and hot water reheat.")
    d.add_heading("Base Bid", 1)
    base = [("Rooftop units, 4 ea, furnish and install, curbs and crane", "LS", 186400.00),
            ("Ductwork and duct insulation", "LS", 94250.00),
            ("VAV terminal boxes, 22 ea, installed", "LS", 41800.00),
            ("Hot water reheat piping and specialties", "LS", 57300.00),
            ("DDC controls and programming", "LS", 38900.00),
            ("Test, adjust and balance", "LS", 9600.00),
            ("Startup, commissioning support", "LS", 6400.00)]
    t = d.add_table(rows=1, cols=3)
    t.style = "Table Grid"
    for c, h in zip(t.rows[0].cells, ["Description", "Basis", "Amount"]):
        c.text = h
    for n, u, a in base:
        r = t.add_row().cells
        r[0].text, r[1].text, r[2].text = n, u, money(a)
    r = t.add_row().cells
    r[0].text, r[1].text, r[2].text = "Base bid before markup", "", money(sum(a for *_, a in base))
    d.add_paragraph("")
    d.add_paragraph("Our pricing carries 15% overhead and profit, included in the amounts above; no further markup "
                    "is applied to the base bid. Sales tax is included in material.")
    d.add_heading("Unit Prices", 1)
    d.add_paragraph("The following unit prices are good for additive or deductive work ordered during construction:")
    units = [("Additional VAV box (single duct, DDC)", "EA", 1850.00), ("Additional flex duct, 8\" insulated", "LF", 14.25),
             ("Additional 24x24 supply diffuser", "EA", 212.00), ("Additional thermostat, BACnet", "EA", 485.00),
             ("Insulated spiral duct 12\" dia.", "LF", 38.40)]
    for n, u, p in units:
        d.add_paragraph(f"{n}: {money(p)} {u}", style="List Bullet")
    d.add_paragraph("Time and material rates: Sheet metal journeyman $88.50/hr; Pipefitter $96.00/hr; Controls tech $104.00/hr.")
    d.add_heading("Alternates", 1)
    alts = [("Alternate 1 - Add MERV 13 filtration on all RTUs", "ADD", 6850.00),
            ("Alternate 2 - Deduct economizers (fixed outside air)", "DEDUCT", -11200.00)]
    for n, k, a in alts:
        d.add_paragraph(f"{n}: {k} {money(abs(a))}")
    d.add_heading("Exclusions", 1)
    excl = ["Roof curbs furnished by roofing contractor; we install the units only on provided curbs", "Fire dampers and smoke detection wiring by others",
            "Electrical power wiring and disconnects", "Asbestos or hazardous materials abatement",
            "Painting and finish of exposed duct", "Permits and plan review fees"]
    for e in excl:
        d.add_paragraph(e, style="List Number")
    d.add_heading("Terms", 1)
    d.add_paragraph("This proposal is valid for 45 days. Payment net 30. Warranty one year parts and labor from substantial completion.")
    d.add_paragraph("\nAccepted by: ____________________    Tallgrass Mechanical Services (fictional)")
    d.save(OUT / "past_bid_mechanical_B.docx")
    items = [it(n, u, a, "23", "subcontract", date="2026-12-03") for n, u, a in base]
    items += [it(n, u, p, "23", "subcontract", date="2026-12-03", pricing="unit_price") for n, u, p in units]
    truth("past_bid_mechanical_B.docx", "bid", items,
          markups={"overhead_pct": None, "profit_pct": None, "overhead_profit_combined_pct": 15, "bond_pct": None, "tax_pct": None, "contingency_pct": None},
          labor_rates=[{"name": "Sheet metal journeyman", "rate": 88.5}, {"name": "Pipefitter", "rate": 96.0}, {"name": "Controls tech", "rate": 104.0}],
          alternates=[{"name": n, "amount": a} for n, k, a in alts],
          inclusions=[], exclusions=excl, terms="valid 45 days; net 30; 1 yr warranty",
          proposal_sections=["Introduction", "Base Bid", "Unit Prices", "Alternates", "Exclusions", "Terms"],
          company_name=co, client="Birchfield Construction Group", project="Lakeshore Community Library - HVAC",
          date="2026-12-03", valid_through="2027-01-17",
          wording="narrative; markup stated as '15% overhead and profit' in prose; unit prices written as 'Name: $X UNIT' bullets")


# ---------------------------------------------------------------- 8 scanned bid C
def bid_c():
    from PIL import Image, ImageDraw, ImageFont
    W, H = 1275, 1650
    fp = "/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf"
    fb = "/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf"
    F = lambda s, b=False: ImageFont.truetype(fb if b else fp, s)
    rng = random.Random(77)
    sched = [("Paint walls, 2 coats eggshell", "SF", 0.58, "09"), ("Paint ceilings, flat", "SF", 0.52, "09"),
             ("Paint HM door and frame", "EA", 68.00, "09"), ("Floor prep, patch and level", "SF", 1.15, "09"),
             ("Install LVT 20mil plank", "SF", 6.35, "09"), ("Install carpet tile 24x24", "SF", 5.10, "09"),
             ("Install VCT 12x12", "SF", 3.60, "09"), ("Install 4\" rubber base", "LF", 3.40, "09")]
    excl = ["Wallcovering and special coatings", "Moving of furniture or equipment", "Asbestos abatement of existing floors",
            "Work outside normal hours"]

    def page(draw_fn):
        im = Image.new("L", (W, H), 247)
        dr = ImageDraw.Draw(im)
        draw_fn(dr)
        im = im.rotate(0.7, resample=Image.BICUBIC, expand=False, fillcolor=240)
        from PIL import ImageFilter
        im = im.filter(ImageFilter.GaussianBlur(0.9))
        noise = Image.frombytes("L", (W, H), rng.randbytes(W * H))
        im = Image.blend(im, noise, 0.07)
        buf = io.BytesIO()
        im.save(buf, "JPEG", quality=55)
        return buf.getvalue()

    def p1(dr):
        dr.text((100, 90), "BRIGHTWATER PAINT & FLOOR CO.", font=F(40, True), fill=20)
        dr.text((100, 145), "77 Tannery Row - Fairhaven - 555-0123", font=F(22), fill=40)
        dr.line((100, 190, 1175, 190), fill=30, width=3)
        dr.text((100, 230), "PROPOSAL", font=F(34, True), fill=20)
        for i, l in enumerate(["Date: November 30, 2026", "To: Birchfield Construction Group",
                               "Project: Lakeshore Community Library - Finishes", "Valid for 30 days from date above"]):
            dr.text((100, 290 + i * 40), l, font=F(26), fill=25)
        dr.text((100, 490), "UNIT PRICE SCHEDULE", font=F(28, True), fill=20)
        cols = [100, 660, 780, 960, 1175]
        y = 545
        for x, h in zip(cols, ["Description", "Qty", "Unit", "Unit Price"]):
            dr.text((x + 8, y), h, font=F(24, True), fill=20)
        y += 42
        for r in sched:
            dr.line((100, y, 1175, y), fill=60, width=1)
            qty = {"SF": 6400, "EA": 42, "LF": 1850}[r[1]] if r[0].startswith(("Paint", "Floor")) else {"SF": 3200, "EA": 42, "LF": 1850}[r[1]]
            dr.text((108, y + 8), r[0], font=F(24), fill=25)
            dr.text((668, y + 8), f"{qty:,}", font=F(24), fill=25)
            dr.text((788, y + 8), r[1], font=F(24), fill=25)
            dr.text((968, y + 8), f"${r[2]:,.2f}", font=F(24), fill=25)
            y += 52
        dr.line((100, y, 1175, y), fill=60, width=1)
        for x in cols[:-1] + [1175]:
            dr.line((x, 545, x, y), fill=60, width=1)
        dr.text((100, 1650 - 120), "Page 1 of 2", font=F(20), fill=60)

    def p2(dr):
        dr.text((100, 90), "BRIGHTWATER PAINT & FLOOR CO.", font=F(30, True), fill=20)
        dr.line((100, 140, 1175, 140), fill=30, width=3)
        dr.text((100, 180), "MARKUPS", font=F(28, True), fill=20)
        for i, l in enumerate(["Overhead ........ 12%", "Profit ........... 8%", "Sales tax ....... 6.5% on material",
                               "Bond ............. not included"]):
            dr.text((120, 235 + i * 40), l, font=F(26), fill=25)
        dr.text((100, 450), "EXCLUSIONS", font=F(28, True), fill=20)
        for i, l in enumerate(excl):
            dr.text((120, 505 + i * 40), f"{i + 1}. {l}", font=F(26), fill=25)
        dr.text((100, 740), "Quantities are estimates; measured quantities govern. Net 30 days.", font=F(24), fill=25)
        dr.text((100, 900), "Accepted by: ____________________   Date: ________", font=F(26), fill=25)
        dr.text((100, 1000), "Mara Ostrander, Estimator (fictional)", font=F(24), fill=25)
        dr.text((100, 1650 - 120), "Page 2 of 2", font=F(20), fill=60)

    jpgs = [page(p1), page(p2)]
    c = rl_canvas.Canvas(str(OUT / "past_bid_scanned_C.pdf"), pagesize=(8.5 * inch, 11 * inch), invariant=1)
    for j in jpgs:
        c.drawImage(ImageReader(io.BytesIO(j)), 0, 0, 8.5 * inch, 11 * inch)
        c.showPage()
    c.save()
    items = [it(n, u, p, t, "subcontract", date="2026-11-30") for n, u, p, t in sched]
    truth("past_bid_scanned_C.pdf", "bid", items,
          markups={"overhead_pct": 12, "profit_pct": 8, "bond_pct": None, "tax_pct": 6.5, "contingency_pct": None},
          labor_rates=[], inclusions=[], exclusions=excl, terms="valid 30 days; net 30",
          proposal_sections=["UNIT PRICE SCHEDULE", "MARKUPS", "EXCLUSIONS"],
          company_name="Brightwater Paint & Floor Co.", client="Birchfield Construction Group", date="2026-11-30",
          valid_through="2026-12-30", note="scanned image-only PDF (no text layer); needs OCR")


# ---------------------------------------------------------------- 9 lumber quote
def lumber_quote():
    co = "Northfork Lumber & Building Supply"
    ss, small = pdf_styles()
    # (item#, desc, qty, uom, price_text, price, divisor, trade, unit_out)
    L = [
        ("SPF-2408", "2x4x8 SPF stud grade", 600, "PC", "3.85", 3.85, 1, "06", "EA"),
        ("DF-21016", "2x10x16 DF #2 & Btr", 48, "PC", "28.40", 28.40, 1, "06", "EA"),
        ("SPF-2416M", "2x4x16 SPF #2 (bulk)", 6.4, "MBF", "695.00", 695.00, 1, "06", "MBF"),
        ("PLY-34T", "3/4\" T&G subfloor OSB 4x8", 120, "PC", "34.60", 34.60, 1, "06", "EA"),
        ("PLY-12C", "1/2\" CDX plywood 4x8", 90, "PC", "31.25", 31.25, 1, "06", "EA"),
        ("NL-16D", "16d sinker nails, 50 lb", 4, "BX", "88.00", 88.00, 1, "06", "BX"),
        ("HG-LUS28", "LUS28 joist hanger", 400, "EA", "142.00/C", 142.00, 100, "06", "EA"),
        ("SCR-DW114", "1-1/4\" drywall screws", 25000, "EA", "41.50 per M", 41.50, 1000, "09", "EA"),
        ("BLK-2X4", "2x4 treated blocking, bundle of 30", 12, "BDL", "96.00", 96.00, 1, "06", "BDL"),
        ("INS-R19", "R-19 kraft batt 6-1/4\" x 15\"", 2400, "SF", "0.58", 0.58, 1, "07", "SF"),
        ("WRB-9", "Housewrap 9' x 100'", 6, "RL", "164.00", 164.00, 1, "07", "RL"),
    ]
    data = [["Line", "Item #", "Description", "Qty", "UOM", "Unit Price", "Ext"]]
    sub = 0
    for i, (no, d, q, u, ptxt, p, div, tr, uo) in enumerate(L, 1):
        ext = round(q * p / div, 2) if div > 1 else round(q * p, 2)
        sub += ext
        data.append([str(i * 10), no, Paragraph(d, small), f"{q:,}", u, ptxt, money(ext)])
    freight = 385.00
    taxable = sub
    tax = round(taxable * 0.06, 2)
    total = round(sub + freight + tax, 2)

    def onpage(c, d):
        c.saveState()
        c.setFont("Helvetica-Bold", 15)
        c.drawString(0.8 * inch, 10.35 * inch, co)
        c.setFont("Helvetica", 9)
        c.drawString(0.8 * inch, 10.15 * inch, "1200 Sawmill Pike - Millbrook - 555-0166")
        c.line(0.8 * inch, 10.05 * inch, 7.7 * inch, 10.05 * inch)
        c.restoreState()

    st = [Paragraph("QUOTE #Q-48213", ss["Title"]),
          Paragraph("Quote date: 11/09/2026 &nbsp;&nbsp; Valid through: 12/09/2026<br/>Salesperson: R. Kettering (fictional) &nbsp;&nbsp; Terms: Net 30<br/>"
                    "Bill to: Birchfield Construction Group<br/>Ship to: Lakeshore Community Library, 400 Shore Dr, Fairhaven", ss["Normal"]),
          Spacer(1, 10),
          tbl(data, [0.45 * inch, 0.95 * inch, 2.2 * inch, 0.65 * inch, 0.5 * inch, 1.0 * inch, 0.95 * inch], align_right=(3, 5, 6)),
          Spacer(1, 8),
          tbl([["Material subtotal", money(sub)], ["Freight / delivery (2 loads)", money(freight)], ["Sales tax 6.00%", money(tax)],
               ["QUOTE TOTAL", money(total)]], [5.0 * inch, 1.7 * inch], header=False, align_right=(1,)),
          Spacer(1, 10), Paragraph("Prices guaranteed through the valid-through date. Lumber prices float with the market and are subject to change at order.", small)]
    make_doc(OUT / "supplier_quote_lumber.pdf", onpage, "Quote").build(st, onFirstPage=onpage, onLaterPages=onpage)
    items = []
    for no, d, q, u, ptxt, p, div, tr, uo in L:
        items.append(it(d, uo, p / div, tr, "material", vendor=co, date="2026-11-09", code=no,
                        source_price_text=ptxt, quantity=q, source_uom=u))
    truth("supplier_quote_lumber.pdf", "quote", items, vendor=co, date="2026-11-09", valid_through="2026-12-09",
          quote_number="Q-48213", freight=freight, tax_pct=6, total=total,
          notes="'/C' = per 100, 'per M' = per 1000 (truth unit_cost already per single EA); MBF stays per 1000 board feet.")


# ---------------------------------------------------------------- 10 invoice
def invoice():
    co = "Amberlight Electrical Supply"
    ss, small = pdf_styles()
    L = [  # item, desc, qty, uom, price, per, trade, unit_out
        ("EMT-050", "1/2\" EMT conduit 10' stick", 2000, "C", 78.50, 100, "26", "LF"),
        ("MC-122", "MC cable 12/2 solid", 1500, "C", 189.00, 100, "26", "LF"),
        ("THHN-12S", "THHN #12 solid black", 5000, "M", 148.00, 1000, "26", "LF"),
        ("THHN-12W", "THHN #12 solid white", 2500, "M", 148.00, 1000, "26", "LF"),
        ("BX-4S", "4\" sq box 1-1/2\" deep", 150, "EA", 1.45, 1, "26", "EA"),
        ("RC-20", "Receptacle 20A duplex SG", 120, "EA", 2.85, 1, "26", "EA"),
        ("LED-24T", "2x4 LED troffer 40W", 36, "EA", 68.50, 1, "26", "EA"),
        ("EMTC-050", "1/2\" EMT conn set screw", 400, "C", 62.00, 100, "26", "EA"),
    ]
    data = [["Item", "Description", "Qty", "UOM", "Unit Price", "Amount"]]
    sub = 0
    for no, d, q, u, p, per, tr, uo in L:
        amt = round(q * p / per, 2)
        sub += amt
        data.append([no, Paragraph(d, small), f"{q:,}", u, money(p), money(amt)])
    disc = round(-sub * 0.02, 2)
    net = sub + disc
    tax = round(net * 0.065, 2)
    total = round(net + tax, 2)

    def onpage(c, d):
        c.saveState()
        c.setFont("Helvetica-Bold", 15)
        c.drawString(0.8 * inch, 10.35 * inch, co)
        c.setFont("Helvetica", 9)
        c.drawString(0.8 * inch, 10.15 * inch, "88 Foundry Street - Millbrook - 555-0109")
        c.line(0.8 * inch, 10.05 * inch, 7.7 * inch, 10.05 * inch)
        c.restoreState()

    st = [Paragraph("INVOICE", ss["Title"]),
          Paragraph("Invoice #: INV-720394 &nbsp;&nbsp; Date: 10/14/2026<br/>PO: LCL-0457 &nbsp;&nbsp; Terms: Net 30 &nbsp;&nbsp; Due: 11/13/2026<br/>Sold to: Birchfield Construction Group", ss["Normal"]),
          Spacer(1, 10),
          tbl(data, [0.9 * inch, 2.4 * inch, 0.7 * inch, 0.5 * inch, 1.0 * inch, 1.2 * inch], align_right=(2, 4, 5)),
          Spacer(1, 8),
          tbl([["Subtotal", money(sub)], ["Prompt-pay discount 2%", money(disc)], ["Sales tax 6.50%", money(tax)],
               ["TOTAL DUE", money(total)]], [5.0 * inch, 1.7 * inch], header=False, align_right=(1,)),
          Spacer(1, 10), Paragraph("UOM C = per hundred, M = per thousand. Qty is in pieces/feet; amount = Qty / divisor x unit price.", small)]
    make_doc(OUT / "invoice_electrical_supply.pdf", onpage, "Invoice").build(st, onFirstPage=onpage, onLaterPages=onpage)
    items = [it(d, uo, p / per, tr, "material", vendor=co, date="2026-10-14", code=no, source_uom=u, source_price=p, quantity=q)
             for no, d, q, u, p, per, tr, uo in L]
    truth("invoice_electrical_supply.pdf", "invoice", items, vendor=co, date="2026-10-14", invoice_number="INV-720394",
          po="LCL-0457", terms="Net 30", discount_pct=2, tax_pct=6.5, total=total,
          notes="Line unit_cost is per single LF/EA (unit price / 100 or / 1000 for C/M).")


# ---------------------------------------------------------------- 11 QuickBooks
def quickbooks():
    cols = ["Product/Service Name", "SKU", "Type", "Sales Description", "Sales Price / Rate", "Income Account",
            "Purchase Description", "Purchase Cost", "Expense Account", "Quantity On Hand", "Reorder Point", "Taxable"]
    rows = [  # name, sku, type, sdesc, sale, pdesc, cost, qoh, tax, trade, cat
        ("Labor:Carpenter", "", "Service", "Carpenter labor, per hour", 95.00, "", None, "", "09", "labor"),
        ("Labor:Laborer", "", "Service", "General laborer, per hour", 62.00, "", None, "", "09", "labor"),
        ("Labor:Painter", "", "Service", "Painter, per hour", 78.00, "", None, "", "09", "labor"),
        ("Drywall:5/8 Type X 4x12", "GWB-58X-412", "Non-inventory", "5/8\" Type X gypsum board 4x12", 24.50, "5/8 Type X 4x12 sheet", 17.85, "", "09", "material"),
        ("Drywall:1/2 Regular 4x8", "GWB-12R-48", "Inventory", "1/2\" regular gypsum board 4x8", 13.25, "1/2 reg 4x8 sheet", 9.35, 84, "09", "material"),
        ("Drywall:Joint Compound 4.5gal", "JC-45", "Inventory", "Joint compound 4.5 gal", 24.00, "AP compound pail", 16.75, 22, "09", "material"),
        ("Drywall:Corner Bead 10ft", "CB-114-10", "Non-inventory", "Corner bead 1-1/4\" x 10'", 2.40, "Cornerbead 10'", 1.45, "", "09", "material"),
        ("Framing:3-5/8 Stud 20ga 10ft", "STD-3620-10", "Inventory", "3-5/8\" 20ga metal stud 10'", 7.40, "Stud 3-5/8 20ga 10'", 5.12, 310, "09", "material"),
        ("Framing:3-5/8 Track 20ga 10ft", "TRK-3620-10", "Inventory", "3-5/8\" 20ga track 10'", 6.80, "Track 3-5/8 20ga 10'", 4.76, 140, "09", "material"),
        ("Ceiling:ACT 2x4 Fissured", "ACT-F24", "Non-inventory", "ACT 2x4 fissured tile", 1.95, "", None, "", "09", "material"),
        ("Ceiling:Main Tee 12ft", "GR-MT-12", "Non-inventory", "Grid main tee 12'", 6.10, "Main tee 12'", 4.18, "", "09", "material"),
        ("Electrical:Duplex Receptacle 20A", "RC-20", "Non-inventory", "20A duplex receptacle", 5.50, "Receptacle 20A", 2.85, "", "26", "material"),
        ("Electrical:MC Cable 12/2 per ft", "MC-122-FT", "Non-inventory", "MC cable 12/2 per ft", 2.60, "MC 12/2 per ft", 1.89, "", "26", "material"),
        ("Plumbing:PVC DWV 2in per ft", "PVC-2-FT", "Non-inventory", "PVC 2\" DWV per ft", 3.10, "PVC 2\" per ft", 2.10, "", "22", "material"),
        ("Doors:HM Frame 3070", "HM-3070", "Non-inventory", "HM frame 3070 16ga", 245.00, "HM frame 3070", 168.00, "", "08", "material"),
        ("Doors:Lever Lockset Storeroom", "LK-STR", "Non-inventory", "Lever lockset, storeroom function", 205.00, "Lockset storeroom", 142.00, "", "08", "material"),
        ("Equipment:Scissor Lift Rental", "", "Service", "Scissor lift rental per day", 195.00, "", None, "", "01", "equipment"),
        ("Equipment:Dumpster 20yd", "", "Service", "20 yd dumpster haul, each", 585.00, "Dumpster haul", 420.00, "", "01", "equipment"),
        ("Subs:Painting Sub (per SF)", "", "Service", "Painting subcontract per SF", 1.20, "", None, "", "09", "subcontract"),
        ("Subs:Flooring Sub (per SF)", "", "Service", "Flooring install subcontract per SF", 4.85, "Flooring sub per SF", 3.60, "", "09", "subcontract"),
        ("Concrete:Ready-mix 4000psi", "RM-4000", "Non-inventory", "Ready-mix concrete 4000 psi per CY", 195.00, "Concrete 4000 per CY", 158.50, "", "03", "material"),
        ("Misc:Fasteners Allowance", "", "Non-inventory", "Fasteners and consumables", 150.00, "", None, "", "01", "other"),
    ]
    items = []
    with open(OUT / "quickbooks_items.csv", "w", newline="", encoding="utf-8-sig") as fh:
        w = csv.writer(fh)
        w.writerow(cols)
        for n, sku, typ, sd, sale, pd, cost, qoh, tr, cat in rows:
            inc = "Services" if typ == "Service" else "Sales of Product Income"
            exp = "Cost of Goods Sold" if cost is not None else ""
            w.writerow([n, sku, typ, sd, f"{sale:.2f}", inc, pd, "" if cost is None else f"{cost:.2f}", exp, qoh, 10 if qoh != "" else "",
                        "Y" if typ != "Service" else "N"])
            items.append(it(n, None, cost if cost is not None else sale, tr, cat, code=sku or None, sales_price=sale, purchase_cost=cost))
    truth("quickbooks_items.csv", "qb_items", items, company_name="Brookline Builders Co (fictional)", date="2026-11-30",
          notes="No unit column in QBO; unit null. unit_cost = Purchase Cost when present else Sales Price. UTF-8 BOM; 'Parent:Child' names.")

    # purchases by vendor
    vend = {
        "Ridgeline Drywall Supply": [("01/12/2026", "Bill", "10441", "Drywall:5/8 Type X 4x12", "5/8 Type X 4x12", 200, 17.85, "09"),
                                    ("01/12/2026", "Bill", "10441", "Framing:3-5/8 Stud 20ga 10ft", "Studs 3-5/8 20ga 10'", 300, 5.12, "09"),
                                    ("02/20/2026", "Bill", "10502", "Drywall:Joint Compound 4.5gal", "AP compound", 24, 16.75, "09"),
                                    ("02/27/2026", "Vendor Credit", "CR-77", "Drywall:5/8 Type X 4x12", "Damaged sheets returned", -6, 17.85, "09")],
        "Amberlight Electrical Supply": [("03/03/2026", "Bill", "720101", "Electrical:MC Cable 12/2 per ft", "MC 12/2 per ft", 1500, 1.89, "26"),
                                         ("03/03/2026", "Bill", "720101", "Electrical:Duplex Receptacle 20A", "Receptacle 20A SG", 120, 2.85, "26")],
        "Northfork Lumber & Building Supply": [("04/14/2026", "Check", "5521", "Lumber", "2x4x8 SPF stud", 600, 3.85, "06"),
                                               ("04/14/2026", "Check", "5521", "Lumber", "3/4 T&G OSB 4x8", 120, 34.60, "06"),
                                               ("05/09/2026", "Bill", "88231", "Lumber", "2x10x16 DF #2", 48, 28.40, "06")],
        "Stonebridge Materials Co": [("06/02/2026", "Bill", "SB-3321", "Concrete:Ready-mix 4000psi", "Ready-mix 4000 psi", 40, 158.50, "03")],
    }
    wb = openpyxl.Workbook()
    ws = wb.active
    ws.title = "Purchases by Vendor Detail"
    ws["A1"] = "Brookline Builders Co (fictional)"
    ws["A2"] = "Purchases by Vendor Detail"
    ws["A3"] = "January - December 2026"
    for a in ("A1", "A2", "A3"):
        ws[a].font = BOLD
        ws.merge_cells(f"{a}:I{a[1:]}")
        ws[a].alignment = Alignment(horizontal="center")
    hdr = ["Date", "Transaction Type", "Num", "Product/Service", "Memo/Description", "Qty", "Rate", "Amount", "Balance"]
    for c, h in enumerate(hdr, 1):
        ws.cell(5, c, h).font = BOLD
    r = 6
    grand = 0
    pitems = []
    for v, lines in vend.items():
        ws.cell(r, 1, v).font = BOLD
        r += 1
        bal = 0
        for d, ty, num, ps, memo, q, rate, tr in lines:
            amt = round(q * rate, 2)
            bal = round(bal + amt, 2)
            vals = [d, ty, num, ps, memo, q, rate, amt, bal]
            for c, x in enumerate(vals, 1):
                ws.cell(r, c, x)
            ws.cell(r, 1).alignment = Alignment(indent=1)
            iso = dt.datetime.strptime(d, "%m/%d/%Y").strftime("%Y-%m-%d")
            pitems.append(it(memo, None, rate, tr, "material", vendor=v, date=iso, code=num, product_service=ps,
                             credit=True if q < 0 else None))
            r += 1
        ws.cell(r, 1, f"Total for {v}").font = BOLD
        ws.cell(r, 8, bal).font = BOLD
        grand += bal
        r += 2
    ws.cell(r, 1, "TOTAL").font = BOLD
    ws.cell(r, 8, round(grand, 2)).font = BOLD
    ws.column_dimensions["D"].width = 32
    ws.column_dimensions["E"].width = 28
    save_wb(wb, "quickbooks_purchases_by_vendor.xlsx")
    truth("quickbooks_purchases_by_vendor.xlsx", "qb_purchases", pitems, company_name="Brookline Builders Co (fictional)",
          date="2026-12-31", grand_total=round(grand, 2),
          notes="Vendor group header rows carry the vendor name in column A only; 'Total for ...' and TOTAL rows are not items; one vendor credit has negative Qty.")


# ---------------------------------------------------------------- 12 planswift / bluebeam
def takeoff_exports():
    wb = openpyxl.Workbook()
    ws = wb.active
    ws.title = "Estimate Report"
    ws["A1"] = "PlanSwift Estimate Report (style)"
    ws["A2"] = "Job: Alder Street Medical Office TI  -  Estimator: fictional"
    for c, h in enumerate(["Name", "Quantity", "Units", "Cost Each", "Markup %", "Price Each", "Total"], 1):
        ws.cell(4, c, h).font = BOLD
    groups = [
        ("Interior Partitions", "09", [("Partition Type A 3-5/8 @16 OC 5/8 GWB x2", 1240, "LF", 21.40), ("Partition Type B 6 @16 OC 5/8 GWB x2", 310, "LF", 27.85),
                                      ("Hang 5/8 Type X both sides", 24800, "SF", 1.05), ("Tape and finish L4", 24800, "SF", 0.92)]),
        ("Ceilings", "09", [("ACT 2x4 fissured w/ grid", 8600, "SF", 3.90), ("GWB ceiling 5/8 hard lid", 640, "SF", 4.60)]),
        ("Flooring", "09", [("LVT plank 20mil", 3200, "SF", 5.40), ("Carpet tile 24x24", 5100, "SF", 4.35), ("Rubber base 4in", 1850, "LF", 2.90)]),
        ("Doors", "08", [("HM frame 3070 w/ SC door", 36, "EA", 665.00), ("Lever lockset storeroom", 36, "EA", 148.00)]),
    ]
    items = []
    r = 5
    for g, tr, lines in groups:
        ws.cell(r, 1, g).font = BOLD
        r += 1
        gt = 0
        for n, q, u, cost in lines:
            mk = 15
            price = round(cost * 1.15, 2)
            tot = round(q * price, 2)
            gt += tot
            ws.cell(r, 1, "    " + n)
            for c, v in enumerate([q, u, cost, mk, price, tot], 2):
                ws.cell(r, c, v)
            items.append(it(n, u, cost, tr, "subcontract" if "Partition" in n else "material", price_each=price, markup_pct=mk, quantity=q))
            r += 1
        ws.cell(r, 1, f"Subtotal - {g}").font = Font(italic=True)
        ws.cell(r, 7, round(gt, 2))
        r += 2
    ws.column_dimensions["A"].width = 48
    save_wb(wb, "planswift_export.xlsx")
    truth("planswift_export.xlsx", "takeoff_export", items, company_name="fictional estimator", date="2026-11-30",
          notes="Cost Each is the library cost; Price Each includes 15% markup. Folder rows and Subtotal rows are not items. Names are indented with spaces.")

    cols = ["Subject", "Page Label", "Label", "Author", "Date", "Status", "Layer", "Space", "Measurement", "Length", "Area", "Count", "Comments", "Unit Price"]
    subs = [("Partition Type A", "LF", 18.90, "09"), ("Partition Type B", "LF", 24.50, "09"), ("ACT 2x4 Ceiling", "SF", 4.10, "09"),
            ("LVT Flooring", "SF", 6.30, "09"), ("Rubber Base", "LF", 3.15, "09"), ("Door D1", "EA", 612.00, "08"), ("Door D2 Pair", "EA", 1150.00, "08"),
            ("Fire Caulk Penetration", "EA", 22.50, "07")]
    rng = random.Random(5)
    pages = ["A1.1", "A1.2", "A1.3"]
    for fname, priced in (("bluebeam_markups.csv", True), ("bluebeam_quantities_only.csv", False)):
        rows = []
        for si, (s, u, p, tr) in enumerate(subs):
            for pg in pages[: 2 + si % 2]:
                q = round(rng.uniform(20, 400), 1) if u != "EA" else rng.randint(2, 14)
                length = f"{q:,.2f} ft" if u == "LF" else ""
                area = f"{q * 10:,.1f} sf" if u == "SF" else ""
                cnt = str(q) if u == "EA" else ""
                meas = length or area or ""
                row = [s, pg, "", "jlee", f"11/{3 + si}/2026 9:{14 + si}:22 AM", "None", "Takeoff", "Paper", meas, length, area, cnt, "", ]
                if priced:
                    row.append(f"${p:,.2f}")
                rows.append(row)
        with open(OUT / fname, "w", newline="", encoding="utf-8-sig") as fh:
            w = csv.writer(fh)
            w.writerow(cols if priced else cols[:-1])
            w.writerows(rows)
        if priced:
            items = [it(s, u, p, tr, "subcontract" if "Partition" in s else "material") for s, u, p, tr in subs]
            truth(fname, "takeoff_export", items, notes="Custom 'Unit Price' column; each Subject repeats per page (dedupe by Subject).")
        else:
            truth(fname, "takeoff_export", [], notes="Quantities only (no prices): importer should report nothing to import.")


# ---------------------------------------------------------------- 13 JobTread
def jobtread():
    rows = [
        ("Metal Stud 3-5/8 20ga 10ft", "3-5/8\" 20ga stud", "0920 Framing", "Materials", "EA", 5.12, 7.40, "09"),
        ("5/8 Type X GWB 4x12", "Gypsum board", "0925 Drywall", "Materials", "SHT", 17.85, 24.50, "09"),
        ("Drywall Hang & Finish L4", "Install and finish", "0925 Drywall", "Subcontractor", "SF", 1.95, 2.60, "09"),
        ("ACT 2x4 Fissured", "Ceiling tile", "0951 Ceilings", "Materials", "SF", 1.38, 2.10, "09"),
        ("Carpenter - Journeyman", "Hourly labor", "0600 Carpentry", "Labor", "HR", 61.64, 95.00, "06"),
        ("Laborer", "Hourly labor", "0100 General", "Labor", "HR", 42.00, 62.00, "01"),
        ("Scissor Lift - Day", "19ft electric", "0150 Equipment", "Equipment", "DAY", 165.00, 195.00, "01"),
        ("Dumpster 20yd", "Haul and dump", "0150 Equipment", "Equipment", "EA", 420.00, 585.00, "01"),
        ("Interior Paint Walls 2 Coats", "Sub price", "0990 Painting", "Subcontractor", "SF", 0.72, 1.20, "09"),
        ("LVT Plank Install", "Sub price", "0965 Flooring", "Subcontractor", "SF", 3.60, 4.85, "09"),
        ("LVT Plank Material", "20 mil", "0965 Flooring", "Materials", "SF", 3.65, 4.90, "09"),
        ("HM Frame 3070", "16ga welded", "0810 Doors", "Materials", "EA", 168.00, 245.00, "08"),
        ("SC Wood Door 3070", "Birch veneer", "0810 Doors", "Materials", "EA", 245.00, 340.00, "08"),
        ("Lockset Storeroom", "Grade 2 lever", "0871 Hardware", "Materials", "EA", 142.00, 205.00, "08"),
        ("Ready-mix 4000psi", "Delivered", "0330 Concrete", "Materials", "CY", 158.50, 195.00, "03"),
        ("Rebar #4 Placed", "Furnish and place", "0320 Rebar", "Subcontractor", "LF", 0.52, 0.80, "03"),
        ("CMU 8 inch Standard", "8x8x16", "0420 Masonry", "Materials", "EA", 2.38, 3.40, "04"),
        ("EMT 1/2 inch", "10 ft stick", "2605 Conduit", "Materials", "LF", 0.785, 1.20, "26"),
        ("MC Cable 12/2", "Per foot", "2605 Conduit", "Materials", "LF", 1.89, 2.60, "26"),
        ("LED Troffer 2x4", "40W 4000K", "2651 Lighting", "Materials", "EA", 68.50, 98.00, "26"),
        ("PVC DWV 2 inch", "Per foot", "2205 Piping", "Materials", "LF", 2.10, 3.10, "22"),
        ("RTU 5 Ton", "Gas/Electric", "2374 HVAC", "Materials", "EA", 11250.00, 14800.00, "23"),
        ("Permit Allowance", "Misc fees", "0100 General", "Other", "LS", 1800.00, 1800.00, "01"),
        ("Sealant Backer & Caulk", "Per tube", "0790 Sealants", "Materials", "EA", 6.20, 9.00, "07"),
    ]
    cat = {"Materials": "material", "Labor": "labor", "Subcontractor": "subcontract", "Equipment": "equipment", "Other": "other"}
    items = []
    with open(OUT / "jobtread_cost_catalog.csv", "w", newline="", encoding="utf-8") as fh:
        w = csv.writer(fh)
        w.writerow(["Name", "Description", "Cost Code", "Cost Type", "Unit", "Unit Cost", "Unit Price", "Taxable"])
        for n, d, cc, ct, u, uc, up, tr in rows:
            w.writerow([n, d, cc, ct, u, f"{uc:.2f}" if uc >= 1 else f"{uc:.3f}", f"{up:.2f}", "TRUE" if ct == "Materials" else "FALSE"])
            items.append(it(n, u, uc, tr, cat[ct], code=cc.split()[0], unit_price=up))
    truth("jobtread_cost_catalog.csv", "cost_catalog", items, company_name="fictional",
          notes="Cost Code is '<4 digits> <name>' not a CSI division; trade derived from the cost code/description. Unit Cost is cost, Unit Price is the sell price.")


# ---------------------------------------------------------------- 14 labor
def labor():
    wb = openpyxl.Workbook()
    ws = wb.active
    ws.title = "Rates"
    ws["A1"] = "Labor Rate Sheet - 2026 (FICTIONAL)"
    ws["A1"].font = Font(bold=True, size=13)
    for c, h in enumerate(["Classification", "Base Wage", "Burden %", "Fringe $/hr", "Loaded Rate"], 1):
        ws.cell(3, c, h).font = BOLD
    cl = [("Carpenter - Journeyman", 38.50, 31, 11.20), ("Carpenter - Apprentice", 26.00, 31, 6.40), ("Taper / Finisher", 36.00, 31, 10.40),
          ("Laborer", 24.00, 29, 7.10), ("Foreman", 44.00, 31, 12.60), ("Painter", 33.00, 30, 9.20), ("Floor Layer", 35.50, 30, 9.80),
          ("Electrician - Journeyman", 46.00, 33, 14.50), ("Plumber / Pipefitter", 47.50, 33, 15.10), ("Operator (Equipment)", 41.00, 32, 12.00)]
    rates = {}
    for i, (n, b, bu, fr) in enumerate(cl, 4):
        loaded = round(b * (1 + bu / 100) + fr, 2)
        rates[n] = loaded
        for c, v in enumerate([n, b, bu / 100, fr, loaded], 1):
            ws.cell(i, c, v)
        ws.cell(i, 3).number_format = "0%"
    r = 4 + len(cl) + 2
    ws.cell(r, 1, "CREW-DAY BLOCK (8 hr)").font = BOLD
    r += 1
    for c, h in enumerate(["Crew", "Make-up", "Hours", "Crew $/day"], 1):
        ws.cell(r, c, h).font = BOLD
    crews = [("Framing Crew A", [("Foreman", 1), ("Carpenter - Journeyman", 3), ("Laborer", 1)]),
             ("Finish Crew", [("Taper / Finisher", 3), ("Laborer", 1)]),
             ("Flooring Crew", [("Floor Layer", 2), ("Laborer", 1)])]
    crew_t = []
    for nm, mem in crews:
        r += 1
        day = round(sum(rates[k] * q for k, q in mem) * 8, 2)
        ws.cell(r, 1, nm)
        ws.cell(r, 2, " + ".join(f"{q} {k}" for k, q in mem))
        ws.cell(r, 3, 8)
        ws.cell(r, 4, day)
        crew_t.append({"name": nm, "members": [{"name": k, "qty": q} for k, q in mem], "hours": 8, "cost_per_day": day})
    ws.column_dimensions["A"].width = 28
    ws.column_dimensions["B"].width = 44
    save_wb(wb, "labor_rates.xlsx")
    truth("labor_rates.xlsx", "labor_rates", [], labor_rates=[{"name": k, "rate": v} for k, v in rates.items()], crews=crew_t,
          company_name="fictional", date="2026-01-01", notes="Loaded Rate = base * (1+burden) + fringe; crew-day rows are not rate rows.")


README = """# Library-import corpus (FICTIONAL)

Generated by `scripts/library_import_corpus.py` (deterministic: `python scripts/library_import_corpus.py <outdir>`).
Every company, person, project and price here is invented; nothing is from a real vendor or customer.
Each file has a `<file>.truth.json` with the expected extraction (`kind`, `items`, and for bids the
markups, labor rates, inclusions/exclusions, proposal section order). In `items`, `unit_cost` is always
per single `unit` (C/M/`/C`/`per M` pricing is already divided out; `source_unit`/`source_price` keep the original).
`unit_cost: null` means the file gives no usable price (TBD/call).

| File | What is messy |
|---|---|
| drywall_framing_prices.xlsx | title block, merged title cells, header on row 5, section rows, a formula subtotal row, abbreviations, split Mat'l/Labor columns (labor becomes `<name> - labor` items), units EA/LF/SF/MSF/SHT/BX/RL, Waste column |
| multi_trade_master.xlsx | 4 sheets (Cover notes, Flooring header row 3, Paint header row 1, Doors-HW header row 2); prices as text `$1,234.50`; one `TBD`, one `call`; SY / SF / PR / GAL units |
| electrical_prices_legacy.xls | legacy BIFF; `Cat No, Desc, UOM, Price`; UOM C (per 100) and M (per 1000) |
| plumbing_hvac.csv | 2-line preamble, quoted descriptions with commas, `$11,250.00` prices, EA/LF/TON/LB, two divisions in one file |
| concrete_masonry_sitework.csv | blank row, divider row and footer note; CY/SY/LF/EA/TON; rebar per LB and per LF; CMU per EA and per SF; four divisions |
| past_bid_interiors_A.pdf | typed 3-page bid: priced schedule, labor rate table, summary (OH 10, profit 8, bond 1.5, tax 7 on material), bullet inclusions/exclusions/qualifications, 30-day terms |
| past_bid_mechanical_B.docx | narrative Word proposal: lump-sum base bid table, "Name: $X UNIT" unit-price bullets, alternates, "15% overhead and profit" in prose, numbered exclusions |
| past_bid_scanned_C.pdf | image-only 2-page scan (0.7 deg rotation, noise, blur, JPEG); no text layer, needs OCR |
| supplier_quote_lumber.pdf | quote with MBF, PC, BDL, `/C`, `per M` pricing, freight, tax |
| invoice_electrical_supply.pdf | invoice with C and M UOM, 2% prompt-pay discount line, tax |
| quickbooks_items.csv | QBO Products and Services export columns, BOM, `Parent:Child` names, Service/Non-inventory/Inventory, some Sales-only, some with Purchase Cost; no unit column |
| quickbooks_purchases_by_vendor.xlsx | title rows, vendor group headers, per-vendor totals, grand total, running Balance, one vendor credit (negative qty) |
| planswift_export.xlsx | estimate-report style: folder rows, indented names, subtotals, Cost Each vs Price Each (15% markup) |
| bluebeam_markups.csv | Markups List export with a custom `Unit Price` column; each Subject repeats per page |
| bluebeam_quantities_only.csv | same list without prices; truth items empty |
| jobtread_cost_catalog.csv | Name/Description/Cost Code/Cost Type/Unit/Unit Cost/Unit Price/Taxable; cost codes are not CSI divisions |
| labor_rates.xlsx | base/burden/fringe/loaded rates plus a crew-day block; truth has `labor_rates` and `crews`, no items |

Truth `trade` is a 2-digit CSI division; `category` is material|labor|equipment|subcontract|other.
"""


def main():
    for f in (drywall, multi_trade, electrical_xls, plumbing_hvac, concrete, bid_a, bid_b, bid_c, lumber_quote, invoice,
              quickbooks, takeoff_exports, jobtread, labor):
        f()
    (OUT / "README.md").write_text(README)
    for k, v in SUMMARY.items():
        print(f"{k}: {v} items")


if __name__ == "__main__":
    main()
