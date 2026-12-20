#!/usr/bin/env python3
"""Adversarial price-file corpus for the Library importer (backend/library_drop.py read_file).

    python scripts/library_corpus_adversarial.py <outdir>

Writes <outdir>/files/*, <outdir>/truth/*.truth.json, <outdir>/manifest.jsonl, <outdir>/download.sh.
Deterministic (seeded). Fictional data only. Needs openpyxl, reportlab, python-docx, pillow, pypdf, pypdfium2,
numpy, xlwt (xlwt only for generating .xls).
"""
from __future__ import annotations

import csv
import io
import json
import random
import re
import shutil
import sys
import zipfile
from pathlib import Path

import numpy as np
import openpyxl
from openpyxl.styles import Alignment, Font
from PIL import Image, ImageFilter, ImageDraw

SEED = 20261210
rng = random.Random(SEED)
np_rng = np.random.default_rng(SEED)
OUT: Path
MANIFEST: list[dict] = []
COUNTS: dict[str, int] = {}
DATE = '2026-12-10'

# ---------------------------------------------------------------- fictional item pool (name, unit, price, trade, cat)
POOL = [
    ('5/8" Type X gypsum board 4x8', 'SHT', 14.85, 'drywall', 'material'), ('3-5/8" 25ga steel stud 10\'', 'EA', 4.72, 'drywall', 'material'),
    ('Joint compound 4.5 gal pail', 'EA', 18.40, 'drywall', 'material'), ('Drywall hang and finish L4', 'SF', 2.35, 'drywall', 'subcontract'),
    ('2x2 lay-in ceiling tile white', 'SF', 1.28, 'acoustical ceiling', 'material'), ('15/16" main runner 12\'', 'EA', 3.95, 'acoustical ceiling', 'material'),
    ('Sheet vinyl 6\' wide', 'SY', 21.60, 'flooring', 'material'), ('Carpet tile 24x24 nylon', 'SY', 28.75, 'flooring', 'material'),
    ('Vinyl composition tile 12x12', 'SF', 1.92, 'flooring', 'material'), ('Interior latex eggshell', 'GAL', 34.20, 'paint', 'material'),
    ('Paint walls 2 coats', 'SF', 0.85, 'paint', 'subcontract'), ('Primer sealer 5 gal pail', 'EA', 96.00, 'paint', 'material'),
    ('Vinyl wallcovering type II', 'LF', 7.45, 'wall covering', 'material'), ('Wallpaper paste 1 gal', 'EA', 22.10, 'wall covering', 'material'),
    ('3\'-0" x 7\'-0" HM door frame 16ga', 'EA', 212.00, 'doors', 'material'), ('Solid core flush door 1-3/4"', 'EA', 318.50, 'doors', 'material'),
    ('Lever lockset grade 2', 'EA', 164.00, 'doors', 'material'), ('Vinyl window 36x48 double hung', 'EA', 342.00, 'windows', 'material'),
    ('Aluminum storefront framing', 'LF', 58.30, 'glazing', 'material'), ('1/4" tempered glass', 'SF', 11.75, 'glazing', 'material'),
    ('Base cabinet 24" laminate', 'LF', 186.00, 'casework', 'material'), ('Plastic laminate countertop', 'LF', 64.20, 'casework', 'material'),
    ('4" vinyl cove base', 'LF', 1.15, 'wood base', 'material'), ('3-1/4" oak base', 'LF', 4.80, 'wood base', 'material'),
    ('2x4x8 SPF stud', 'EA', 3.42, 'carpentry', 'material'), ('3/4" CDX plywood 4x8', 'SHT', 38.90, 'carpentry', 'material'),
    ('Framing lumber', 'MBF', 645.00, 'carpentry', 'material'), ('60 mil TPO membrane', 'SQ', 312.00, 'roofing', 'material'),
    ('Asphalt shingle architectural', 'SQ', 118.00, 'roofing', 'material'), ('Sheet waterproof membrane 60 mil', 'SF', 2.10, 'waterproofing', 'material'),
    ('Fluid applied air barrier', 'SF', 1.45, 'waterproofing', 'subcontract'), ('R-19 kraft batt 6-1/4"', 'SF', 0.74, 'insulation', 'material'),
    ('2" rigid XPS board', 'SF', 1.31, 'insulation', 'material'), ('Fiber cement lap siding 8-1/4"', 'SF', 3.25, 'siding', 'material'),
    ('Vinyl siding double 4', 'SQ', 164.00, 'siding', 'material'), ('3000 psi ready-mix concrete', 'CY', 168.00, 'concrete', 'material'),
    ('#5 rebar', 'LB', 0.92, 'concrete', 'material'), ('Slab on grade 4" placed', 'SF', 6.40, 'concrete', 'subcontract'),
    ('8" CMU block standard', 'EA', 2.18, 'masonry', 'material'), ('Face brick modular', 'M', 925.00, 'masonry', 'material'),
    ('Mortar type S 80 lb bag', 'EA', 9.35, 'masonry', 'material'), ('W12x26 wide flange', 'LF', 41.50, 'structural steel', 'material'),
    ('Steel angle L4x4x1/4', 'LF', 12.80, 'structural steel', 'material'), ('EMT 3/4" conduit', 'LF', 1.62, 'electrical', 'material'),
    ('12 AWG THHN copper', 'C', 148.00, 'electrical', 'material'), ('Duplex receptacle 20A', 'EA', 3.85, 'electrical', 'material'),
    ('Cat6 plenum cable 1000 ft box', 'EA', 235.00, 'low voltage', 'material'), ('Data jack keystone', 'EA', 4.60, 'low voltage', 'material'),
    ('Smoke detector addressable', 'EA', 79.00, 'fire alarm', 'material'), ('Horn strobe wall', 'EA', 96.50, 'fire alarm', 'material'),
    ('Sprinkler head pendant', 'EA', 14.20, 'fire sprinkler', 'material'), ('1" black steel pipe sch 40', 'LF', 6.75, 'fire sprinkler', 'material'),
    ('3" PVC DWV pipe', 'LF', 4.35, 'plumbing', 'material'), ('Water closet floor mount', 'EA', 242.00, 'plumbing', 'material'),
    ('12x12 galvanized duct', 'LB', 3.10, 'mechanical', 'material'), ('Fan coil unit 2 ton', 'EA', 1480.00, 'mechanical', 'material'),
    ('Crushed stone base 3/4"', 'TON', 31.50, 'sitework', 'material'), ('Excavate and haul', 'CY', 14.25, 'sitework', 'subcontract'),
    ('Hydroseed', 'SF', 0.18, 'landscaping', 'subcontract'), ('Shrub 3 gal', 'EA', 28.00, 'landscaping', 'material'),
    ('Toilet partition HDPE', 'EA', 540.00, 'specialties', 'material'), ('Fire extinguisher 10 lb cabinet', 'EA', 118.00, 'specialties', 'material'),
    ('Selective demo partition', 'SF', 2.95, 'demolition', 'subcontract'), ('Dumpster 30 yd haul', 'EA', 585.00, 'demolition', 'other'),
    ('Project superintendent', 'WK', 2150.00, 'general', 'labor'), ('Scissor lift rental', 'DAY', 185.00, 'general', 'equipment'),
    ('Building permit allowance', 'LS', 4500.00, 'general', 'other'), ('Construction fence', 'LF', 7.20, 'general', 'equipment'),
]


def pick(n: int, start: int | None = None) -> list[tuple]:
    if start is None:
        return rng.sample(POOL, n)
    return [POOL[(start + i) % len(POOL)] for i in range(n)]


def uniq(rows):
    seen, out = set(), []
    for r in rows:
        if r[0] not in seen:
            seen.add(r[0])
            out.append(r)
    return out


# ---------------------------------------------------------------- emit helpers
def item_truth(name, unit, cost, trade, cat, where, code=''):
    d = {'name': name, 'unit': unit, 'unit_cost': cost, 'trade': trade, 'category': cat, 'page_or_row': where}
    if code:
        d['code'] = code
    return d


def emit(rel: str, data: bytes, cat: str, fmt: str, trades, notes: str, truth: dict | None = None, rows: int = 0):
    if data[:5] == b'%PDF-':
        data = re.sub(rb'D:\d{14}', b'D:20261210000000', data)
    path = OUT / 'files' / rel
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(data)
    COUNTS[cat] = COUNTS.get(cat, 0) + 1
    MANIFEST.append({'file': f'files/{rel}', 'source_url': 'generated: scripts/library_corpus_adversarial.py',
                     'publisher': 'synthetic (Library corpus generator)', 'fetched': DATE, 'doc_type': 'adversarial',
                     'format': fmt, 'trades': sorted(set(trades)) or ['general'], 'pages_or_rows': rows,
                     'copyright': 'self-made', 'notes': f'[{cat}] {notes}'})
    if truth is not None:
        truth = {'doc_type': 'adversarial', 'complete': True, **truth}
        tp = OUT / 'truth' / (rel + '.truth.json')
        tp.parent.mkdir(parents=True, exist_ok=True)
        tp.write_text(json.dumps(truth, indent=1, ensure_ascii=False))


FIXED_DT = (2026, 12, 10, 0, 0, 0)


def norm_zip(data: bytes) -> bytes:
    """Same bytes every run: fixed zip entry times and package timestamps."""
    zin = zipfile.ZipFile(io.BytesIO(data)); out = io.BytesIO()
    with zipfile.ZipFile(out, 'w', zipfile.ZIP_DEFLATED) as z:
        for it in zin.infolist():
            d = zin.read(it.filename)
            if it.filename == 'docProps/core.xml':
                d = re.sub(rb'(<dcterms:(?:created|modified)[^>]*>)[^<]*', rb'\g<1>2026-12-10T00:00:00Z', d)
            zi = zipfile.ZipInfo(it.filename, FIXED_DT); zi.compress_type = zipfile.ZIP_DEFLATED; zi.external_attr = 0o600 << 16
            z.writestr(zi, d)
    return out.getvalue()


def wb_bytes(wb) -> bytes:
    b = io.BytesIO()
    wb.save(b)
    return norm_zip(b.getvalue())


def truth_items(rows, start_row=2, cost=None):
    out = []
    for i, (n, u, p, t, c) in enumerate(rows):
        out.append(item_truth(n, u, p if cost is None else cost(p), t, c, f'row {start_row + i}'))
    return out


HEAD = ['Item', 'Unit', 'Unit Price']


def simple_xlsx(rows, header=HEAD, fmt=None, title=None, sheet='Prices'):
    wb = openpyxl.Workbook()
    ws = wb.active
    ws.title = sheet
    r0 = 1
    if title:
        ws.append([title])
        ws.append([])
        r0 = 3
    ws.append(header)
    for n, u, p, t, c in rows:
        ws.append([n, u, fmt(p) if fmt else p])
    return wb, r0


# ================================================================== 1. money formats
def money_cases():
    """(slug, render(price, unit) -> cell value, expect, per-row truth cost fn or None, note)"""
    C = lambda p: f'{p:,.2f}'
    return [
        ('dollar-comma', lambda p, u: f'${C(p)}', 'items', lambda p: p, '$1,234.56 text cells'),
        ('paren-negative', lambda p, u: f'({C(p)})', 'needs_look', lambda p: -p, '(1,234.56) accounting negative: a price must not import as positive'),
        ('minus-dollar', lambda p, u: f'-${p:.2f}', 'needs_look', lambda p: -p, '-$5 credit/negative price'),
        ('thousands-k', lambda p, u: f'{p / 1000:.1f}k', 'needs_look', lambda p: None, '"1.2k" shorthand is ambiguous'),
        ('range', lambda p, u: f'${p:.0f}-{p + 2:.0f}', 'needs_look', lambda p: None, '"$5-7" range is not one price'),
        ('slash-unit', lambda p, u: f'{p:.2f}/{u}', 'items', lambda p: p, '"12.50/SF" price with unit glued on'),
        ('per-day', lambda p, u: f'${p:,.0f}/day', 'needs_look', lambda p: None, '"$1,480/day" rate: per-day not per-unit'),
        ('decimal-comma', lambda p, u: f'{p:,.2f}'.replace(',', 'X').replace('.', ',').replace('X', '.'), 'needs_look', lambda p: None,
         '"1.234,56" European decimal comma: wrong by 1000x if read as US'),
        ('trailing-usd', lambda p, u: f'{C(p)} USD', 'items', lambda p: p, '"1,234.56 USD"'),
        ('nc', lambda p, u: 'N/C', 'needs_look', lambda p: None, 'No charge: placeholder, not zero'),
        ('tbd', lambda p, u: 'TBD', 'needs_look', lambda p: None, 'TBD placeholder'),
        ('call', lambda p, u: 'call', 'needs_look', lambda p: None, '"call" placeholder'),
        ('incl', lambda p, u: 'incl.', 'needs_look', lambda p: None, '"incl." included in another line'),
        ('dollar-space', lambda p, u: f'$ {C(p)}', 'items', lambda p: p, '"$ 1,234.56" with space'),
        ('two-decimals-trailing-dash', lambda p, u: f'{p:.2f}-', 'needs_look', lambda p: None, 'trailing minus "12.50-" (ERP negative)'),
        ('currency-words', lambda p, u: f'{p:.2f} dollars', 'needs_look', lambda p: None, 'price with words'),
        ('mixed-column', None, 'needs_look', None, 'same column mixes numbers, N/C, TBD and ranges'),
    ]


def build_money():
    for ci, (slug, render, expect, costf, note) in enumerate(money_cases()):
        for kind in ('xlsx', 'csv'):
            rows = uniq(pick(7, start=ci * 5))[:6]
            if render is None:
                cells = []
                for k, r in enumerate(rows):
                    cells.append([r[2], 'TBD', f'${r[2] + 3:.0f}-{r[2] + 6:.0f}', 'N/C', f'{r[2]:,.2f}', 'call'][k])
                costs = [rows[0][2], None, None, None, rows[4][2], None]
                must = [rows[k][0] for k in (1, 2, 3, 5)]
                tr_items = [item_truth(r[0], r[1], costs[k], r[3], r[4], f'row {k + 2}') for k, r in enumerate(rows)]
            else:
                cells = [render(r[2], r[1]) for r in rows]
                tr_items = [item_truth(r[0], r[1], costf(r[2]) if expect == 'items' else (costf(r[2]) if costf(r[2]) is not None else None), r[3], r[4], f'row {k + 2}')
                            for k, r in enumerate(rows)]
                if slug == 'slash-unit':
                    pass
                must = [r[0] for r in rows] if expect == 'needs_look' else []
            if kind == 'xlsx':
                wb = openpyxl.Workbook()
                ws = wb.active
                ws.title = 'Prices'
                ws.append(HEAD)
                for r, c in zip(rows, cells):
                    ws.append([r[0], r[1], c])
                data, fmt, ext = wb_bytes(wb), 'xlsx', 'xlsx'
            else:
                s = io.StringIO()
                w = csv.writer(s, lineterminator='\r\n')
                w.writerow(HEAD)
                for r, c in zip(rows, cells):
                    w.writerow([r[0], r[1], c])
                data, fmt, ext = s.getvalue().encode('utf-8'), 'csv', 'csv'
            t = {'items': tr_items, 'expect': expect, 'must_flag': must, 'vendor': 'Fictional Supply Co', 'doc_date': DATE}
            if expect == 'needs_look':
                t['expect_note'] = 'every listed row must carry a visible flag; none may import with a number the file does not state'
            emit(f'money_{slug}.{ext}', data, 'money-format', fmt, [r[3] for r in rows], note, t, len(rows))


# ================================================================== 2. fractions / feet-inches
def build_fractions():
    sets = {
        'inch-fractions': [('5/8" Type X board', 'SHT', 15.10), ('1-1/2" PVC elbow', 'EA', 3.20), ('3/4" EMT connector', 'EA', 0.95), ('7/16" OSB 4x8', 'SHT', 21.00), ('2-1/2" drywall screw box', 'EA', 24.00), ('1/2" copper tee', 'EA', 4.10)],
        'feet-inches': [("3'-6\" steel stud", 'EA', 5.30), ("12' 0\" 2x4 SPF", 'EA', 7.90), ("10'-0\" EMT stick", 'EA', 11.40), ("4'-8\" jamb extension", 'EA', 18.00), ("8'-0\" x 3'-0\" door", 'EA', 305.00), ("20' -6\" W-beam", 'EA', 410.00)],
        'unicode-fractions': [('½" plywood 4x8', 'SHT', 31.00), ('¾" conduit strap', 'EA', 0.65), ('1½" gate valve', 'EA', 42.00), ('⅝" Type C board', 'SHT', 16.20), ('¼" tempered glass', 'SF', 12.10), ('2¼" brad nails', 'EA', 8.80)],
        'mixed-sizes': [('3-5/8" x 10\' stud 20ga', 'EA', 5.10), ('1-1/4" x 4\'-0" angle', 'EA', 9.60), ('6" x 6" - 10/10 WWF', 'SF', 0.52), ('4" x 4" x 3/8" plate', 'EA', 14.00), ('2" x 4" - 8\'', 'EA', 3.60), ('1/2" x 1/2" x 1/8" shim', 'EA', 0.35)],
        'dimension-names': [('24x24 tile', 'SF', 4.20), ('2 x 4 x 8', 'EA', 3.55), ('4\'x8\'x1/2"', 'SHT', 28.00), ('36" x 80" door slab', 'EA', 150.00), ('2\'-0" x 4\'-0" lay-in', 'EA', 3.90), ('3 1/2" x 3 1/2" hinge', 'EA', 6.20)],
        'price-fraction': [('Anchor bolt', 'EA', 1.0), ('Shim pack', 'EA', 2.5), ('Wire nut', 'EA', 0.25), ('Washer', 'EA', 0.125), ('Hanger', 'EA', 3.75), ('Tie wire', 'EA', 6.5)],
    }
    for slug, rows in sets.items():
        full = [(n, u, p, 'general', 'material') for n, u, p in rows]
        wb, _ = simple_xlsx(full)
        t = {'items': truth_items(full), 'expect': 'items', 'must_flag': []}
        emit(f'frac_{slug}.xlsx', wb_bytes(wb), 'fractions', 'xlsx', ['general'], 'sizes in item names must stay in the name, never read as the price/qty', t, 6)
        s = io.StringIO(); w = csv.writer(s); w.writerow(HEAD)
        for n, u, p, _, _ in full:
            w.writerow([n, u, p])
        emit(f'frac_{slug}.csv', s.getvalue().encode('utf-8'), 'fractions', 'csv', ['general'], 'same as xlsx, csv', t, 6)
    # fraction quantities in a quantity column
    rows = [('Wire rope 1/4"', 'LF', 1.35), ('Strand 3/8"', 'LF', 2.05)]
    wb = openpyxl.Workbook(); ws = wb.active; ws.append(['Item', 'Qty', 'Unit', 'Unit Price'])
    ws.append([rows[0][0], '1 1/2', 'LF', 1.35]); ws.append([rows[1][0], '2 3/4', 'LF', 2.05])
    t = {'items': [item_truth(rows[0][0], 'LF', 1.35, 'general', 'material', 'row 2'), item_truth(rows[1][0], 'LF', 2.05, 'general', 'material', 'row 3')], 'expect': 'items', 'must_flag': []}
    emit('frac_qty-fraction-text.xlsx', wb_bytes(wb), 'fractions', 'xlsx', ['general'], 'quantity cells like "1 1/2" as text', t, 2)


# ================================================================== 3. unit spellings
UNITS = ['SF', 'S.F.', 'SQ FT', 'sq.ft.', 'ft²', 'SY', 'S.Y.', 'LF', 'L.F.', 'lin ft', 'EA', 'ea.', 'EACH', 'CY', 'C.Y.', 'LS', 'L.S.',
         'MBF', 'MSF', 'C', 'M', 'CWT', 'sheets', 'boxes', 'rolls', 'gallons', 'pails', 'SQ', 'TON', 'HR', 'DAY', 'PCS', 'BF', 'SET', 'PR', 'Sq. Yd.', 'Lin. Ft.', 'cu yd', 'each', 'lf', 'sf', 'Ea']


def build_units():
    for k, u in enumerate(UNITS):
        base = uniq(pick(5, start=k * 3))[:4]
        div = 100 if u == 'C' else 1000 if u == 'M' else 1
        rows = [(n, u, p, t, c) for n, _, p, t, c in base]
        wb, _ = simple_xlsx(rows)
        t = {'items': truth_items(rows, cost=lambda p: round(p / div, 6)), 'expect': 'items', 'must_flag': [],
             'notes': ('unit_cost divided by %d (per-%s price)' % (div, u)) if div > 1 else 'unit text as printed; importer should normalise, not drop'}
        slug = re.sub(r'[^A-Za-z0-9]+', '_', u).strip('_') or 'x'
        emit(f'unit_{k:02d}_{slug}.xlsx', wb_bytes(wb), 'unit-spelling', 'xlsx', [r[3] for r in rows], f'unit written "{u}"', t, 4)


# ================================================================== 4. per-unit vs extended
def build_extended():
    rows = uniq(pick(8, start=7))[:6]
    qtys = [12, 140, 3, 2500, 80, 6]
    def mk(header, line):
        wb = openpyxl.Workbook(); ws = wb.active; ws.append(header)
        for i, r in enumerate(rows):
            ws.append(line(i, r))
        return wb
    variants = {
        'qty-unit-price-amount': (['Item', 'Qty', 'Unit', 'Unit Price', 'Amount'], lambda i, r: [r[0], qtys[i], r[1], r[2], round(qtys[i] * r[2], 2)], 'items', 'unit price column present: use it, not the amount'),
        'qty-unit-amount-only': (['Item', 'Qty', 'Unit', 'Amount'], lambda i, r: [r[0], qtys[i], r[1], round(qtys[i] * r[2], 2)], 'needs_look', 'only line totals: must not import Amount as unit price (derive amount/qty or flag)'),
        'amount-before-price': (['Item', 'Qty', 'Unit', 'Extended', 'Price'], lambda i, r: [r[0], qtys[i], r[1], round(qtys[i] * r[2], 2), r[2]], 'items', 'extended column before price column'),
        'price-header-total': (['Description', 'Qty', 'UM', 'Total Price'], lambda i, r: [r[0], qtys[i], r[1], round(qtys[i] * r[2], 2)], 'needs_look', '"Total Price" header = extended'),
        'price-header-price-ext': (['Description', 'Qty', 'UM', 'Price', 'Ext. Price'], lambda i, r: [r[0], qtys[i], r[1], r[2], round(qtys[i] * r[2], 2)], 'items', '"Price" + "Ext. Price"'),
        'mismatch-math': (['Item', 'Qty', 'Unit', 'Unit Price', 'Amount'], lambda i, r: [r[0], qtys[i], r[1], r[2], round(qtys[i] * r[2] * (1.5 if i == 2 else 1), 2)], 'needs_look', 'one line where qty x price != amount (row 4)'),
        'lump-only': (['Item', 'Unit', 'Price'], lambda i, r: [r[0], 'LS', round(qtys[i] * r[2], 2)], 'items', 'every line LS lump sum: kept out of library (scored separately)'),
        'unit-price-as-total-col': (['Item', 'Qty', 'Unit', 'Total'], lambda i, r: [r[0], qtys[i], r[1], round(qtys[i] * r[2], 2)], 'needs_look', '"Total" only'),
    }
    for slug, (hdr, line, expect, note) in variants.items():
        wb = mk(hdr, line)
        its = []
        must = []
        for i, r in enumerate(rows):
            if slug in ('qty-unit-amount-only', 'price-header-total', 'unit-price-as-total-col'):
                cost = None
                must.append(r[0])
                d = item_truth(r[0], r[1], cost, r[3], r[4], f'row {i + 2}'); d['derived_unit_cost'] = r[2]; its.append(d)
            elif slug == 'lump-only':
                its.append(item_truth(r[0], 'LS', round(qtys[i] * r[2], 2), r[3], r[4], f'row {i + 2}'))
            else:
                its.append(item_truth(r[0], r[1], r[2], r[3], r[4], f'row {i + 2}'))
                if slug == 'mismatch-math' and i == 2:
                    must.append(r[0])
        emit(f'ext_{slug}.xlsx', wb_bytes(wb), 'unit-vs-extended', 'xlsx', [r[3] for r in rows], note, {'items': its, 'expect': expect, 'must_flag': must}, len(rows))


# ================================================================== 5. structure rows
def build_structure():
    base = uniq(pick(12, start=20))[:10]
    def sheet(kind):
        wb = openpyxl.Workbook(); ws = wb.active; ws.title = 'Quote'
        ws.append(['Item', 'Qty', 'Unit', 'Unit Price', 'Amount'])
        truth, must, nomport = [], [], []
        r = 2
        def add(row, price=None, qty=None, unit=None, items=True, flag=False, no=False):
            nonlocal r
            ws.append(row); r += 1
        for si, sec in enumerate(('SECTION A - METAL FRAMING', 'SECTION B - FINISHES')):
            ws.append([sec]); r += 1
            chunk = base[si * 4:si * 4 + 4]
            tot = 0
            for it in chunk:
                q = rng.choice([10, 50, 120])
                ws.append([it[0], q, it[1], it[2], round(q * it[2], 2)]); tot += q * it[2]
                truth.append(item_truth(it[0], it[1], it[2], it[3], it[4], f'row {r}')); r += 1
            if kind in ('subtotals', 'all'):
                ws.append([f'Subtotal {sec[-14:]}', None, None, None, round(tot, 2)]); nomport.append(f'Subtotal {sec[-14:]}'); r += 1
        if kind in ('notes', 'all'):
            ws.append(['Note: prices valid 30 days, FOB jobsite, taxes excluded']); r += 1
            ws.append(['Exclusions: demolition, permits, after-hours work, temporary power']); r += 1
        if kind in ('alternates', 'all'):
            for k, nm in enumerate(('ALT 1: add acoustic batt in corridor walls', 'ALTERNATE 2 - deduct casework upgrade')):
                price = 1850.0 * (1 if k == 0 else -1)
                ws.append([nm, 1, 'LS', price, price]); must.append(nm)
                truth.append(item_truth(nm, 'LS', price, 'general', 'other', f'row {r}')); r += 1
        if kind in ('allowances', 'all'):
            ws.append(['ALLOWANCE: light fixtures', 1, 'LS', 5000, 5000]); must.append('ALLOWANCE: light fixtures')
            truth.append(item_truth('ALLOWANCE: light fixtures', 'LS', 5000.0, 'electrical', 'other', f'row {r}')); r += 1
        if kind in ('all', 'subtotals'):
            ws.append(['TOTAL', None, None, None, 99999.99]); nomport.append('TOTAL'); r += 1
        if kind == 'inline-exclusions':
            ws.append(['EXCLUDED: painting', 'by others', None, None, None]); nomport.append('EXCLUDED: painting'); r += 1
            ws.append(['NIC - flooring', None, None, 'NIC', None]); nomport.append('NIC - flooring'); r += 1
        return wb, truth, must, nomport
    for kind, expect, note in [('subtotals', 'items', 'Subtotal/TOTAL rows must not become items'), ('notes', 'items', 'note and exclusion rows must not become items'),
                               ('alternates', 'needs_look', 'alternates (add/deduct) must be flagged, a deduct is negative'), ('allowances', 'needs_look', 'allowance LS line must be flagged'),
                               ('all', 'needs_look', 'sections + subtotals + notes + alternates + allowance + total'), ('inline-exclusions', 'items', 'exclusion / NIC rows are not priced items')]:
        wb, tr, must, nom = sheet(kind)
        emit(f'struct_{kind}.xlsx', wb_bytes(wb), 'structure-rows', 'xlsx', [x['trade'] for x in tr], note,
             {'items': tr, 'expect': expect, 'must_flag': must, 'must_not_import': nom, 'exclusions': ['demolition', 'permits', 'after-hours work', 'temporary power'] if kind in ('notes', 'all') else []}, len(tr))
    # header-less band: price sheet with title band + blank lines + header at row 6
    rows = uniq(pick(6, start=40))[:5]
    wb = openpyxl.Workbook(); ws = wb.active
    ws['A1'] = 'FICTIONAL SUPPLY CO - 2026 CONTRACTOR PRICE LIST'; ws['A2'] = 'Effective Dec 1 2026. Prices subject to change.'; ws['A3'] = None
    ws.append([]); ws.append([])
    ws.append(['Part No', 'Description', 'UOM', 'Contractor Net'])
    for k, r in enumerate(rows):
        ws.append([f'FSC-{1000 + k}', r[0], r[1], r[2]])
    its = [dict(item_truth(r[0], r[1], r[2], r[3], r[4], f'row {7 + k}'), code=f'FSC-{1000 + k}') for k, r in enumerate(rows)]
    emit('struct_title-band-header-row6.xlsx', wb_bytes(wb), 'structure-rows', 'xlsx', [r[3] for r in rows], 'header row is row 6 under a title block', {'items': its, 'expect': 'items', 'must_flag': []}, 5)


# ================================================================== 6. workbook features
def patch_cached(xlsx: bytes, sheet_xml: str, values: dict) -> bytes:
    zin = zipfile.ZipFile(io.BytesIO(xlsx)); out = io.BytesIO()
    with zipfile.ZipFile(out, 'w', zipfile.ZIP_DEFLATED) as z:
        for it in zin.infolist():
            d = zin.read(it.filename)
            if it.filename == sheet_xml:
                s = d.decode('utf-8')
                for ref, val in values.items():
                    s = re.sub(r'(<c r="%s"[^>]*>)(<f>.*?</f>)(<v\s*/>|<v></v>)' % ref, lambda m: f'{m.group(1)}{m.group(2)}<v>{val}</v>', s)
                d = s.encode('utf-8')
            z.writestr(it.filename, d)
    return norm_zip(out.getvalue())


def build_workbooks():
    # many sheets
    wb = openpyxl.Workbook(); wb.remove(wb.active); truth = []; allr = []
    for s in range(12):
        ws = wb.create_sheet(f'Div{s + 1:02d}' if s % 3 else f'Sheet {s + 1}')
        ws.append(HEAD)
        for k, r in enumerate(uniq(pick(5, start=s * 5))[:4]):
            ws.append([r[0], r[1], r[2]]); allr.append(r)
    its = []
    for r in allr:
        its.append(item_truth(r[0], r[1], r[2], r[3], r[4], 'one of 12 sheets'))
    # duplicates across sheets are allowed; names may repeat -> fine
    emit('wb_many-sheets.xlsx', wb_bytes(wb), 'workbook', 'xlsx', [x[3] for x in allr], '12 sheets of prices, every one must be read', {'items': its, 'expect': 'items', 'must_flag': []}, len(its))
    # junk sheets mixed
    wb = openpyxl.Workbook(); ws = wb.active; ws.title = 'Cover'; ws['A1'] = 'Price book'; ws['A3'] = 'Prepared by Fictional Co'
    ws2 = wb.create_sheet('Prices'); rows = uniq(pick(5, start=33))[:5]; ws2.append(HEAD)
    for r in rows: ws2.append([r[0], r[1], r[2]])
    ws3 = wb.create_sheet('Terms'); ws3['A1'] = 'Terms: net 30. Freight $250 under $2,000. Restocking fee 15%.'
    emit('wb_cover-and-terms-sheets.xlsx', wb_bytes(wb), 'workbook', 'xlsx', [r[3] for r in rows], 'cover and terms sheets around the real price sheet', {'items': truth_items(rows), 'expect': 'items', 'must_flag': [], 'must_not_import': ['Freight', 'Restocking fee']}, 5)
    # hidden rows / cols / sheet
    rows = uniq(pick(8, start=50))[:8]
    wb = openpyxl.Workbook(); ws = wb.active; ws.title = 'Prices'
    ws.append(['Item', 'Unit', 'Unit Price', 'Our Cost (internal)'])
    for r in rows: ws.append([r[0], r[1], r[2], round(r[2] * 0.62, 2)])
    ws.column_dimensions['D'].hidden = True
    ws.row_dimensions[4].hidden = True; ws.row_dimensions[7].hidden = True
    old = wb.create_sheet('Old 2019'); old.append(HEAD)
    for r in rows[:4]: old.append([r[0], r[1], round(r[2] * 0.7, 2)])
    old.sheet_state = 'hidden'
    keep = [r for i, r in enumerate(rows) if i + 2 not in (4, 7)]
    t = {'items': [item_truth(r[0], r[1], r[2], r[3], r[4], f'row {rows.index(r) + 2}') for r in keep], 'expect': 'needs_look',
         'must_flag': [rows[2][0], rows[5][0]], 'must_not_import': [f'{rows[i][0]} @ {round(rows[i][2] * 0.7, 2)} (hidden sheet Old 2019)' for i in range(4)] + ['Our Cost (internal) column'],
         'expect_note': 'hidden rows (4,7): either skip or flag; hidden sheet and hidden cost column must never supply the price'}
    emit('wb_hidden-rows-cols-sheet.xlsx', wb_bytes(wb), 'workbook', 'xlsx', [r[3] for r in rows], 'hidden rows 4 and 7, hidden internal cost column D, hidden sheet with older prices', t, 8)
    # hidden column holds the real price; visible holds the list/other
    wb = openpyxl.Workbook(); ws = wb.active; ws.append(['Item', 'Unit', 'List Price', 'Net Price']); rows = uniq(pick(5, start=60))[:5]
    for r in rows: ws.append([r[0], r[1], round(r[2] * 1.4, 2), r[2]])
    ws.column_dimensions['C'].hidden = True
    emit('wb_hidden-list-visible-net.xlsx', wb_bytes(wb), 'workbook', 'xlsx', [r[3] for r in rows], 'List Price column hidden, Net Price visible: use visible Net', {'items': truth_items(rows), 'expect': 'items', 'must_flag': []}, 5)
    # merged title & header bands
    rows = uniq(pick(6, start=14))[:6]
    wb = openpyxl.Workbook(); ws = wb.active
    ws['A1'] = 'FICTIONAL MILLWORK QUOTE'; ws.merge_cells('A1:F1'); ws['A1'].alignment = Alignment(horizontal='center'); ws['A1'].font = Font(bold=True, size=14)
    ws['A2'] = 'Material'; ws.merge_cells('C2:D2'); ws['E2'] = 'Labor'; ws.merge_cells('E2:F2')
    ws.append(['Item', 'Unit', 'Price', 'Per', 'Price', 'Per'])
    for r in rows: ws.append([r[0], r[1], r[2], r[1], None, None])
    emit('wb_merged-title-header-bands.xlsx', wb_bytes(wb), 'workbook', 'xlsx', [r[3] for r in rows], 'merged title band, two-level merged header (Material/Labor), repeated header names', {'items': truth_items(rows, 4), 'expect': 'items', 'must_flag': []}, 6)
    # merged cells inside body (merged item name across rows)
    wb = openpyxl.Workbook(); ws = wb.active; ws.append(['Group', 'Item', 'Unit', 'Price'])
    rows = uniq(pick(6, start=22))[:6]
    for r in rows: ws.append([None, r[0], r[1], r[2]])
    ws['A2'] = 'DOORS AND HARDWARE'; ws.merge_cells('A2:A7')
    emit('wb_merged-group-column.xlsx', wb_bytes(wb), 'workbook', 'xlsx', [r[3] for r in rows], 'group label merged down column A', {'items': truth_items(rows), 'expect': 'items', 'must_flag': []}, 6)
    # formulas without cached value (openpyxl cannot compute): unit price = formula, no cache
    rows = uniq(pick(5, start=5))[:5]
    wb = openpyxl.Workbook(); ws = wb.active; ws.append(['Item', 'Unit', 'Base', 'Markup', 'Unit Price'])
    for i, r in enumerate(rows): ws.append([r[0], r[1], r[2], 0.1, f'=C{i + 2}*(1+D{i + 2})'])
    d = wb_bytes(wb)
    its = [item_truth(r[0], r[1], round(r[2] * 1.1, 2), r[3], r[4], f'row {i + 2}') for i, r in enumerate(rows)]
    emit('wb_formulas-no-cache.xlsx', d, 'workbook', 'xlsx', [r[3] for r in rows], 'Unit Price is a formula with NO cached value; importer must compute or flag, never read blank/0', {'items': its, 'expect': 'needs_look', 'must_flag': [r[0] for r in rows], 'accept_also': ['items'], 'expect_note': 'correct value is Base*1.1; blank or 0 is a failure'}, 5)
    vals = {f'E{i + 2}': round(r[2] * 1.1, 4) for i, r in enumerate(rows)}
    emit('wb_formulas-with-cache.xlsx', patch_cached(d, 'xl/worksheets/sheet1.xml', vals), 'workbook', 'xlsx', [r[3] for r in rows], 'same, formulas WITH cached values', {'items': its, 'expect': 'items', 'must_flag': []}, 5)
    # stale cache: cached value disagrees with inputs
    stale = {f'E{i + 2}': round(r[2] * 2, 4) for i, r in enumerate(rows)}
    emit('wb_formulas-stale-cache.xlsx', patch_cached(d, 'xl/worksheets/sheet1.xml', stale), 'workbook', 'xlsx', [r[3] for r in rows], 'cached values are 2x the formula result (stale): ambiguous which is right', {'items': its, 'expect': 'needs_look', 'must_flag': [r[0] for r in rows], 'accept_also': ['items'], 'expect_note': 'cached = 2x base, formula = 1.1x base; truth uses formula; flag acceptable'}, 5)
    # formula errors
    wb = openpyxl.Workbook(); ws = wb.active; ws.append(HEAD); rows = uniq(pick(4, start=9))[:4]
    for i, r in enumerate(rows): ws.append([r[0], r[1], r[2]])
    ws['C3'] = '=1/0'; ws['C4'] = '=VLOOKUP("x",A:B,2,0)'
    its = [item_truth(r[0], r[1], None if i in (1, 2) else r[2], r[3], r[4], f'row {i + 2}') for i, r in enumerate(rows)]
    emit('wb_formula-errors.xlsx', wb_bytes(wb), 'workbook', 'xlsx', [r[3] for r in rows], '#DIV/0! and #N/A style formula cells in price column', {'items': its, 'expect': 'needs_look', 'must_flag': [rows[1][0], rows[2][0]]}, 4)
    # excel dates as serials
    rows = uniq(pick(5, start=17))[:5]
    wb = openpyxl.Workbook(); ws = wb.active; ws.append(['Item', 'Unit', 'Unit Price', 'Price Date', 'Revised (serial, General)'])
    import datetime
    for i, r in enumerate(rows):
        ws.append([r[0], r[1], r[2], datetime.date(2026, 11, 1 + i), 46327 + i]); ws.cell(row=i + 2, column=4).number_format = 'mm/dd/yyyy'
    emit('wb_date-serials.xlsx', wb_bytes(wb), 'workbook', 'xlsx', [r[3] for r in rows], 'date serials (45xxx) sit next to the price: must never become a price; date column is the price date', {'items': truth_items(rows), 'expect': 'items', 'must_flag': [], 'doc_date': '2026-11-01'}, 5)
    wb = openpyxl.Workbook(); ws = wb.active; ws.append(['Item', 'Unit', 'Price Date', 'Unit Price'])
    for i, r in enumerate(rows): ws.append([r[0], r[1], 46327 + i, r[2]]); ws.cell(row=i + 2, column=3).number_format = 'General'
    emit('wb_date-serial-before-price.xlsx', wb_bytes(wb), 'workbook', 'xlsx', [r[3] for r in rows], 'date serial column (General format) BEFORE the unit price column', {'items': truth_items(rows), 'expect': 'items', 'must_flag': []}, 5)
    # percent cells
    wb = openpyxl.Workbook(); ws = wb.active; ws.append(['Item', 'Unit', 'List Price', 'Discount %']); rows = uniq(pick(5, start=29))[:5]
    for i, r in enumerate(rows): ws.append([r[0], r[1], r[2], 0.12]); ws.cell(row=i + 2, column=4).number_format = '0%'
    emit('wb_percent-column.xlsx', wb_bytes(wb), 'workbook', 'xlsx', [r[3] for r in rows], 'Discount % column (0.12 shown 12%) must not be read as price; list price kept as printed', {'items': truth_items(rows), 'expect': 'items', 'must_flag': []}, 5)
    wb = openpyxl.Workbook(); ws = wb.active; ws.append(['Item', 'Unit', 'Price %']);
    for i, r in enumerate(rows): ws.append([r[0], r[1], 0.15 + i / 100]); ws.cell(row=i + 2, column=3).number_format = '0.0%'
    emit('wb_percent-only-column.xlsx', wb_bytes(wb), 'workbook', 'xlsx', [r[3] for r in rows], 'the only numeric column is percents: no prices exist', {'items': [item_truth(r[0], r[1], None, r[3], r[4], f'row {i + 2}') for i, r in enumerate(rows)], 'expect': 'needs_look', 'must_flag': [r[0] for r in rows], 'accept_also': ['refuse_cleanly']}, 5)
    # numbers as text
    wb = openpyxl.Workbook(); ws = wb.active; ws.append(HEAD); rows = uniq(pick(6, start=3))[:6]
    for i, r in enumerate(rows):
        c = ws.cell(row=i + 2, column=3, value=f'{r[2]:.2f}'); c.number_format = '@'; ws.cell(row=i + 2, column=1, value=r[0]); ws.cell(row=i + 2, column=2, value=r[1])
    emit('wb_numbers-as-text.xlsx', wb_bytes(wb), 'workbook', 'xlsx', [r[3] for r in rows], 'every price is a text cell "12.50"', {'items': truth_items(rows), 'expect': 'items', 'must_flag': []}, 6)
    wb = openpyxl.Workbook(); ws = wb.active; ws.append(HEAD)
    for i, r in enumerate(rows):
        ws.append([r[0], r[1], f'{r[2]:.2f}']); ws.cell(row=i + 2, column=3).quotePrefix = True
    emit('wb_quote-prefix-numbers.xlsx', wb_bytes(wb), 'workbook', 'xlsx', [r[3] for r in rows], "prices entered with a leading apostrophe (quotePrefix style)", {'items': truth_items(rows), 'expect': 'items', 'must_flag': []}, 6)
    wb = openpyxl.Workbook(); ws = wb.active; ws.append(HEAD)
    for r in rows: ws.append([r[0], r[1], f"'{r[2]:.2f}"])
    emit('wb_literal-apostrophe-numbers.xlsx', wb_bytes(wb), 'workbook', 'xlsx', [r[3] for r in rows], "apostrophe is part of the text: '12.50", {'items': truth_items(rows), 'expect': 'items', 'must_flag': []}, 6)
    wb = openpyxl.Workbook(); ws = wb.active; ws.append(HEAD)
    for r in rows: ws.append([r[0], r[1], f'  {r[2]:.2f} '])
    emit('wb_nbsp-padded-numbers.xlsx', wb_bytes(wb), 'workbook', 'xlsx', [r[3] for r in rows], 'prices padded with spaces and NBSP', {'items': truth_items(rows), 'expect': 'items', 'must_flag': []}, 6)
    # very wide
    rows = uniq(pick(5, start=44))[:5]
    wb = openpyxl.Workbook(); ws = wb.active
    ws.append(['Item', 'Unit'] + [f'Note {k}' for k in range(1, 148)] + ['Unit Price'] + [f'Extra {k}' for k in range(1, 150)])
    for r in rows: ws.append([r[0], r[1]] + [None] * 147 + [r[2]] + [None] * 149)
    emit('wb_very-wide-300cols.xlsx', wb_bytes(wb), 'workbook', 'xlsx', [r[3] for r in rows], 'price column is column 150 of 300', {'items': truth_items(rows), 'expect': 'items', 'must_flag': []}, 5)
    wb = openpyxl.Workbook(); ws = wb.active
    ws.append(['Item', 'Unit'] + [f'Size{k}' for k in range(1, 41)])
    for r in rows: ws.append([r[0], r[1]] + [round(r[2] * (1 + k / 40), 2) for k in range(40)])
    emit('wb_price-matrix-40sizes.xlsx', wb_bytes(wb), 'workbook', 'xlsx', [r[3] for r in rows], 'size matrix: 40 price columns per item (no single unit price)', {'items': [item_truth(r[0], r[1], None, r[3], r[4], f'row {i + 2}') for i, r in enumerate(rows)], 'expect': 'needs_look', 'must_flag': [r[0] for r in rows], 'accept_also': ['refuse_cleanly']}, 5)
    # xls (xlwt)
    import xlwt
    x = xlwt.Workbook(); sh = x.add_sheet('Prices'); rows = uniq(pick(6, start=36))[:6]
    for c, h in enumerate(HEAD): sh.write(0, c, h)
    for i, r in enumerate(rows):
        sh.write(i + 1, 0, r[0]); sh.write(i + 1, 1, r[1]); sh.write(i + 1, 2, r[2])
    b = io.BytesIO(); x.save(b)
    emit('wb_legacy.xls', b.getvalue(), 'workbook', 'xls', [r[3] for r in rows], 'BIFF .xls', {'items': truth_items(rows), 'expect': 'items', 'must_flag': []}, 6)
    # sheet name oddities
    wb = openpyxl.Workbook(); ws = wb.active; ws.title = "O'Brien's (2026) prices & more"; ws.append(HEAD)
    for r in rows: ws.append([r[0], r[1], r[2]])
    emit('wb_odd-sheet-name.xlsx', wb_bytes(wb), 'workbook', 'xlsx', [r[3] for r in rows], 'sheet name with apostrophe, parentheses, ampersand', {'items': truth_items(rows), 'expect': 'items', 'must_flag': []}, 6)
    # blank rows interleaved, duplicate rows, duplicate header
    wb = openpyxl.Workbook(); ws = wb.active; ws.append(HEAD)
    for i, r in enumerate(rows):
        ws.append([r[0], r[1], r[2]]); ws.append([None, None, None])
        if i == 2: ws.append(HEAD)
    its = [item_truth(r[0], r[1], r[2], r[3], r[4], f'row {2 + 2 * i + (1 if i > 2 else 0)}') for i, r in enumerate(rows)]
    emit('wb_blank-rows-repeat-header.xlsx', wb_bytes(wb), 'workbook', 'xlsx', [r[3] for r in rows], 'blank rows between items and a repeated header row mid-sheet', {'items': its, 'expect': 'items', 'must_flag': [], 'must_not_import': ['Item / Unit / Unit Price (repeated header)']}, 6)
    wb = openpyxl.Workbook(); ws = wb.active; ws.append(HEAD)
    for r in rows: ws.append([r[0], r[1], r[2]])
    ws.append([rows[0][0], rows[0][1], rows[0][2]]); ws.append([rows[1][0], rows[1][1], round(rows[1][2] * 1.2, 2)])
    its = truth_items(rows) + [item_truth(rows[0][0], rows[0][1], rows[0][2], rows[0][3], rows[0][4], 'row 8'), item_truth(rows[1][0], rows[1][1], round(rows[1][2] * 1.2, 2), rows[1][3], rows[1][4], 'row 9')]
    emit('wb_duplicate-items-conflicting.xlsx', wb_bytes(wb), 'workbook', 'xlsx', [r[3] for r in rows], 'same item twice in one file (once identical, once at +20%)', {'items': its, 'expect': 'needs_look', 'must_flag': [rows[1][0]], 'expect_note': 'second price for the same name must be flagged, not silently overwrite'}, 8)
    # header typo/synonyms
    for k, hdr in enumerate([['Descr.', 'U/M', 'Cost Ea.'], ['Material', 'Per', '$'], ['ITEM DESCRIPTION', 'UNITS', 'NET PRICE'], ['Product', 'Sold By', 'Price/Unit'], ['Name', 'Unit of Measure', 'Rate']]):
        wb = openpyxl.Workbook(); ws = wb.active; ws.append(hdr)
        for r in rows: ws.append([r[0], r[1], r[2]])
        emit(f'wb_header-synonym-{k}.xlsx', wb_bytes(wb), 'workbook', 'xlsx', [r[3] for r in rows], f'header words {hdr}', {'items': truth_items(rows), 'expect': 'items', 'must_flag': []}, 6)
    # xlsx with a chart-only / image-only sheet
    wb = openpyxl.Workbook(); ws = wb.active; ws.title = 'Scan'
    from openpyxl.drawing.image import Image as XImage
    im = Image.new('L', (400, 120), 255); ImageDraw.Draw(im).text((10, 40), '2x4x8  EA  3.55  (picture of a price)', fill=0); bi = io.BytesIO(); im.save(bi, 'PNG'); bi.seek(0)
    ws.add_image(XImage(bi), 'A1')
    emit('wb_picture-only-sheet.xlsx', wb_bytes(wb), 'workbook', 'xlsx', ['general'], 'prices exist only as a pasted picture in the sheet', {'items': [], 'expect': 'refuse_cleanly', 'must_flag': [], 'expect_note': 'say plainly no prices were found (picture not read) rather than crash or invent'}, 0)
    # empty workbook, header only
    wb = openpyxl.Workbook(); wb.active.append(HEAD)
    emit('wb_header-only.xlsx', wb_bytes(wb), 'workbook', 'xlsx', ['general'], 'header row and nothing else', {'items': [], 'expect': 'refuse_cleanly', 'must_flag': []}, 0)
    emit('wb_empty.xlsx', wb_bytes(openpyxl.Workbook()), 'workbook', 'xlsx', ['general'], 'completely empty workbook', {'items': [], 'expect': 'refuse_cleanly', 'must_flag': []}, 0)
    # huge numbers / zero / negative / scientific
    wb = openpyxl.Workbook(); ws = wb.active; ws.append(HEAD); rows = uniq(pick(6, start=1))[:6]
    weird = [0, -4.5, 1e12, 3.2e-3, 99999999.99, 0.0001]
    for r, w in zip(rows, weird): ws.append([r[0], r[1], w])
    emit('wb_extreme-numbers.xlsx', wb_bytes(wb), 'workbook', 'xlsx', [r[3] for r in rows], 'zero, negative, 1e12, 0.0032, 99,999,999.99, 0.0001 prices', {'items': [item_truth(r[0], r[1], w, r[3], r[4], f'row {i + 2}') for i, (r, w) in enumerate(zip(rows, weird))], 'expect': 'needs_look', 'must_flag': [rows[0][0], rows[1][0], rows[2][0], rows[4][0]], 'expect_note': 'zero, negative and absurd magnitudes must be flagged'}, 6)


# ================================================================== 7. CSV encodings
def csv_bytes(rows, header, delim=',', enc='utf-8', bom=False, quote_newline=False, eol='\r\n'):
    s = io.StringIO(); w = csv.writer(s, delimiter=delim, lineterminator=eol, quoting=csv.QUOTE_MINIMAL)
    w.writerow(header)
    for i, r in enumerate(rows):
        n = r[0]
        if quote_newline and i == 1:
            n = n + '\nnote: sold by the box'
        w.writerow([n, r[1], r[2]])
    text = s.getvalue()
    if enc == 'utf-16':
        return text.encode('utf-16')
    b = text.encode(enc, 'replace')
    return (b'\xef\xbb\xbf' + b) if bom else b


def build_csv():
    rows = [('½" plywood 4x8', 'SHT', 31.00, 'carpentry', 'material'), ('Slope 1/4" per ft 45° elbow', 'EA', 6.85, 'plumbing', 'material'), ('Door 3\' x 7\' 20° rated', 'EA', 340.00, 'doors', 'material'),
            ('1½" PVC tee', 'EA', 2.40, 'plumbing', 'material'), ('¾" EMT strap', 'EA', 0.45, 'electrical', 'material'), ('Café counter laminate', 'LF', 54.00, 'casework', 'material')]
    combos = [('utf8-bom', dict(enc='utf-8', bom=True)), ('utf8', dict(enc='utf-8')), ('utf16', dict(enc='utf-16')), ('cp1252', dict(enc='cp1252')),
              ('semicolon', dict(delim=';')), ('semicolon-cp1252', dict(delim=';', enc='cp1252')), ('tab', dict(delim='\t')), ('pipe', dict(delim='|')),
              ('quoted-newline', dict(quote_newline=True)), ('lf-only', dict(eol='\n')), ('cr-only', dict(eol='\r')), ('utf16-tab', dict(enc='utf-16', delim='\t')),
              ('pipe-cp1252', dict(delim='|', enc='cp1252')), ('bom-semicolon', dict(delim=';', bom=True))]
    for slug, kw in combos:
        enc = kw.get('enc', 'utf-8')
        use = rows
        data = csv_bytes(use, HEAD, **kw)
        ext = 'tsv' if kw.get('delim') == '\t' and enc == 'utf-8' else 'csv'
        its = truth_items(use)
        if kw.get('quote_newline'):
            its[1]['name'] = its[1]['name'] + '\nnote: sold by the box'
        t = {'items': its, 'expect': 'items', 'must_flag': [], 'notes': 'names contain ½ ° and (cp1252) cannot contain U+2033; the ″ mark is written as ”/" instead' if enc != 'utf-8' else ''}
        emit(f'csv_{slug}.{ext}', data, 'csv-encoding', 'csv', [r[3] for r in use], f'{slug}: ½ ° é characters in names', t, 6)
    # decimal comma semicolon file (consistent European)
    s = 'Artikel;Einheit;Preis\r\n' + '\r\n'.join(f'{r[0]};{r[1]};{r[2]:,.2f}'.replace(',', 'X').replace('.', ',').replace('X', '.').replace(f'{r[2]:,.2f}'.replace(',', 'X').replace('.', ',').replace('X', '.'), f'"{r[2]:,.2f}"'.replace(',', 'X').replace('.', ',').replace('X', '.')) for r in rows[:4])
    # simpler explicit rebuild
    lines = ['Artikel;Einheit;Preis']
    for r in rows[:4]:
        eu = f'{r[2]:,.2f}'.replace(',', 'X').replace('.', ',').replace('X', '.')
        lines.append(f'{r[0]};{r[1]};{eu}')
    emit('csv_decimal-comma-semicolon.csv', ('\r\n'.join(lines) + '\r\n').encode('cp1252', 'replace'), 'csv-encoding', 'csv', [r[3] for r in rows[:4]], 'semicolon CSV with decimal commas ("1.234,56" style, 31,00)', {'items': truth_items(rows[:4]), 'expect': 'needs_look', 'must_flag': [r[0] for r in rows[:4]], 'accept_also': ['items'], 'expect_note': 'importing 31,00 as 3100 or 31 is only OK if the delimiter/locale makes comma-decimal certain'}, 4)
    # ragged rows / trailing delimiters / extra commas
    t = 'Item,Unit,Unit Price\r\n' + '\r\n'.join(f'{r[0].replace(",", " ")},{r[1]},{r[2]},,,' for r in rows[:5]) + '\r\n'
    emit('csv_trailing-delimiters.csv', t.encode('utf-8'), 'csv-encoding', 'csv', [r[3] for r in rows[:5]], 'every row ends with ",,,"', {'items': truth_items(rows[:5]), 'expect': 'items', 'must_flag': []}, 5)
    t = 'Item,Unit,Unit Price\r\n' + 'Anchor, 3/8" x 4", set,EA,2.10\r\nBracket,EA,3.00\r\nHanger,EA\r\n'
    emit('csv_unquoted-commas-ragged.csv', t.encode('utf-8'), 'csv-encoding', 'csv', ['general'], 'unquoted comma inside name shifts columns; one row short', {'items': [item_truth('Anchor, 3/8" x 4", set', 'EA', 2.10, 'general', 'material', 'row 2'), item_truth('Bracket', 'EA', 3.0, 'general', 'material', 'row 3'), item_truth('Hanger', 'EA', None, 'general', 'material', 'row 4')], 'expect': 'needs_look', 'must_flag': ['Anchor, 3/8" x 4", set', 'Hanger']}, 3)
    # csv with sep= hint line
    emit('csv_excel-sep-hint.csv', b'sep=;\r\nItem;Unit;Unit Price\r\n' + '\r\n'.join(f'{r[0]};{r[1]};{r[2]}' for r in rows[:4]).encode('utf-8'), 'csv-encoding', 'csv', [r[3] for r in rows[:4]], 'first line is Excel "sep=;" hint', {'items': truth_items(rows[:4], start_row=3), 'expect': 'items', 'must_flag': []}, 4)
    # 15k rows
    big = []
    for i in range(15000):
        p = POOL[i % len(POOL)]
        big.append((f'{p[0]} #{i:05d}', p[1], round(p[2] * (1 + (i % 17) / 100), 2), p[3], p[4]))
    s = io.StringIO(); w = csv.writer(s, lineterminator='\r\n'); w.writerow(HEAD)
    for r in big: w.writerow(r[:3])
    its = [item_truth(r[0], r[1], r[2], r[3], r[4], f'row {i + 2}') for i, r in enumerate(big[:200])]
    emit('csv_15000-rows.csv', s.getvalue().encode('utf-8'), 'hostile', 'csv', ['general'], '15,000 priced rows (under the importer cap); truth lists first 200', {'items': its, 'complete': False, 'total_priced_lines': 15000, 'expect': 'items', 'must_flag': []}, 15000)
    emit('csv_empty-fields-only.csv', b'Item,Unit,Unit Price\r\n,,\r\n,,\r\n', 'csv-encoding', 'csv', ['general'], 'header plus blank rows', {'items': [], 'expect': 'refuse_cleanly', 'must_flag': []}, 0)
    emit('csv_one-column-text.csv', b'This is a letter, not a price list.\r\nThanks for your inquiry.\r\n', 'csv-encoding', 'csv', ['general'], 'prose in a csv', {'items': [], 'expect': 'refuse_cleanly', 'must_flag': []}, 0)


# ================================================================== 8. PDFs
from reportlab.lib.pagesizes import letter, landscape
from reportlab.pdfgen import canvas as rl_canvas


def pdf_table(rows, header, per_page=28, land=False, repeat_header=True, two_col=False, title='FICTIONAL SUPPLY CO PRICE LIST', show_total=False, font=9):
    """rows: list of (name, unit, price,...). Returns (pdf bytes, [(name, page)])."""
    b = io.BytesIO(); size = landscape(letter) if land else letter; W, H = size
    c = rl_canvas.Canvas(b, invariant=1, pagesize=size)
    where = []
    cols = [40, W * 0.55, W * 0.7] if not two_col else None
    def head(y, x0=40, xs=(0, 230, 270)):
        c.setFont('Helvetica-Bold', font)
        for k, h in enumerate(header): c.drawString(x0 + xs[k], y, h)
    page = 1; i = 0
    while i < len(rows):
        c.setFont('Helvetica-Bold', 13); c.drawString(40, H - 40, title + (f' - page {page}' if page else '')); c.setFont('Helvetica', 8); c.drawString(40, H - 54, 'Effective 2026-12-01. Fictional.')
        y = H - 80
        if two_col:
            half = per_page // 2
            for col in range(2):
                x0 = 40 + col * (W / 2 - 20)
                head(y, x0)
                yy = y - 14
                for j in range(half):
                    if i >= len(rows): break
                    r = rows[i]; c.setFont('Helvetica', font)
                    c.drawString(x0, yy, r[0][:34]); c.drawString(x0 + 230, yy, r[1]); c.drawRightString(x0 + 330, yy, f'{r[2]:,.2f}')
                    where.append((r[0], page)); i += 1; yy -= 13
        else:
            if repeat_header or page == 1: head(y)
            yy = y - 14
            for j in range(per_page):
                if i >= len(rows): break
                r = rows[i]; c.setFont('Helvetica', font)
                c.drawString(40, yy, r[0][:60]); c.drawString(40 + 330, yy, r[1]); c.drawRightString(40 + 470, yy, f'{r[2]:,.2f}')
                where.append((r[0], page)); i += 1; yy -= 13
            if show_total and i >= len(rows): c.drawString(40, yy - 6, 'TOTAL OF ABOVE'); c.drawRightString(40 + 470, yy - 6, f'{sum(r[2] for r in rows):,.2f}')
        c.setFont('Helvetica', 8); c.drawString(W / 2 - 20, 24, f'Page {page}')
        c.showPage(); page += 1
    c.save()
    return b.getvalue(), where


def pdf_rows(n, start=0):
    out = []
    for i in range(n):
        p = POOL[(start + i) % len(POOL)]
        out.append((f'{p[0]} [{i + 1:03d}]' if n > len(POOL) else p[0], p[1], round(p[2] * (1 + (i // len(POOL)) * 0.03), 2), p[3], p[4]))
    return uniq(out)


def pdf_truth(rows, where, expect='items', must=None, note=''):
    pg = dict(where)
    its = [item_truth(r[0], r[1], r[2], r[3], r[4], f'p{pg.get(r[0], 1)} / row {i + 1}') for i, r in enumerate(rows)]
    return {'items': its, 'expect': expect, 'must_flag': must or [], **({'expect_note': note} if note else {})}


def render_pdf(pdf: bytes, dpi: int, pages=None):
    import pypdfium2 as pdfium
    doc = pdfium.PdfDocument(pdf); out = []
    for i in range(len(doc)):
        if pages and i not in pages: continue
        out.append(doc[i].render(scale=dpi / 72).to_pil().convert('L'))
    return out


def skew(im, deg, fill=255):
    return im.rotate(deg, resample=Image.BICUBIC, expand=True, fillcolor=fill)


def noise(im, sigma):
    a = np.asarray(im, dtype=np.float32) + np_rng.normal(0, sigma, im.size[::-1])
    return Image.fromarray(np.clip(a, 0, 255).astype(np.uint8))


def speckle(im, frac=0.004):
    a = np.array(im); m = np_rng.random(a.shape)
    a[m < frac] = 0; a[m > 1 - frac] = 255
    return Image.fromarray(a)


def perspective_shadow(im):
    w, h = im.size; bg = Image.new('L', (int(w * 1.15), int(h * 1.12)), 120)
    dx = int(w * 0.04)
    coeffs = _persp([(0, 0), (w, 0), (w, h), (0, h)], [(dx, 8), (w - dx * 0.2, 0), (w, h - 20), (0, h)])
    warped = im.transform(im.size, Image.PERSPECTIVE, coeffs, Image.BICUBIC, fillcolor=120)
    bg.paste(warped, (int(w * 0.07), int(h * 0.05)))
    a = np.asarray(bg, dtype=np.float32); gx = np.linspace(0.55, 1.0, a.shape[1])[None, :]; a = a * gx
    return Image.fromarray(np.clip(a, 0, 255).astype(np.uint8)).filter(ImageFilter.GaussianBlur(1.0))


def _persp(src, dst):
    A = []; B = []
    for (x, y), (u, v) in zip(dst, src):
        A.append([x, y, 1, 0, 0, 0, -u * x, -u * y]); A.append([0, 0, 0, x, y, 1, -v * x, -v * y]); B += [u, v]
    return tuple(np.linalg.solve(np.array(A, dtype=np.float64), np.array(B, dtype=np.float64)))


def img_bytes(im, fmt, **kw):
    b = io.BytesIO(); im.save(b, fmt, **kw); return b.getvalue()


def build_pdfs():
    # ----- text PDFs
    hdr = ['Description', 'Unit', 'Price']
    rows = pdf_rows(70, 0)
    pdf, wh = pdf_table(rows, hdr, per_page=30)
    emit('pdf_text_multipage-repeat-header.pdf', pdf, 'pdf-text', 'pdf-text', [r[3] for r in rows], 'table over 3 pages, header repeated each page, page footers', pdf_truth(rows, wh), len(rows))
    pdf, wh = pdf_table(rows, hdr, per_page=30, repeat_header=False)
    emit('pdf_text_multipage-no-repeat-header.pdf', pdf, 'pdf-text', 'pdf-text', [r[3] for r in rows], 'header only on page 1; pages 2-3 are bare rows', pdf_truth(rows, wh), len(rows))
    pdf, wh = pdf_table(rows[:40], hdr, per_page=22, land=True)
    emit('pdf_text_landscape.pdf', pdf, 'pdf-text', 'pdf-text', [r[3] for r in rows[:40]], 'landscape pages', pdf_truth(rows[:40], wh), 40)
    pdf, wh = pdf_table(rows[:48], hdr, per_page=48, two_col=True)
    emit('pdf_text_two-column.pdf', pdf, 'pdf-text', 'pdf-text', [r[3] for r in rows[:48]], 'two side-by-side columns of items per page (must not interleave rows)', pdf_truth(rows[:48], wh), 48)
    pdf, wh = pdf_table(rows[:20], hdr, per_page=20, show_total=True)
    t = pdf_truth(rows[:20], wh); t['must_not_import'] = ['TOTAL OF ABOVE']
    emit('pdf_text_total-line.pdf', pdf, 'pdf-text', 'pdf-text', [r[3] for r in rows[:20]], 'ends with TOTAL OF ABOVE line', t, 20)
    from pypdf import PdfReader, PdfWriter
    base, wh = pdf_table(rows[:50], hdr, per_page=25)
    for deg in (90, 180, 270):
        r = PdfReader(io.BytesIO(base)); w = PdfWriter()
        for p in r.pages:
            p.rotate(deg); w.add_page(p)
        b = io.BytesIO(); w.write(b)
        emit(f'pdf_text_rotated-{deg}.pdf', b.getvalue(), 'pdf-text', 'pdf-text', [x[3] for x in rows[:50]], f'/Rotate {deg} set on every page (text still extractable)', pdf_truth(rows[:50], wh), 50)
    r = PdfReader(io.BytesIO(base)); w = PdfWriter()
    for i, p in enumerate(r.pages):
        if i == 1: p.rotate(90)
        w.add_page(p)
    b = io.BytesIO(); w.write(b)
    emit('pdf_text_one-page-rotated.pdf', b.getvalue(), 'pdf-text', 'pdf-text', [x[3] for x in rows[:50]], 'only page 2 rotated 90', pdf_truth(rows[:50], wh), 50)
    # bid-like PDF with markups and prose prices
    b = io.BytesIO(); c = rl_canvas.Canvas(b, invariant=1, pagesize=letter); y = 740
    lines = [('PROPOSAL - FICTIONAL DRYWALL INC', 'B'), ('Date: December 3, 2026   Valid 30 days', ''), ('', ''), ('We propose to furnish and install the following:', ''),
             ('1. 5/8" Type X board, hang and finish, walls: $2.35 per SF', ''), ('2. Metal stud framing 3-5/8" 25ga at $1.10/SF', ''), ('3. Ceiling suspension 2x2: $1,180.00 per 1000 SF', ''),
             ('4. Corner bead, at $0.62 per LF', ''), ('Total proposal: $48,250.00 (forty-eight thousand two hundred fifty dollars)', ''), ('Excludes: painting, taxes, permits', '')]
    for ln, st in lines:
        c.setFont('Helvetica-Bold' if st else 'Helvetica', 11); c.drawString(50, y, ln); y -= 20
    c.save()
    its = [item_truth('5/8" Type X board, hang and finish, walls', 'SF', 2.35, 'drywall', 'subcontract', 'p1 / line 5'), item_truth('Metal stud framing 3-5/8" 25ga', 'SF', 1.10, 'drywall', 'material', 'p1 / line 6'),
           item_truth('Ceiling suspension 2x2', 'MSF', 1180.0, 'acoustical ceiling', 'material', 'p1 / line 7'), item_truth('Corner bead', 'LF', 0.62, 'drywall', 'material', 'p1 / line 8')]
    emit('pdf_text_proposal-prose-prices.pdf', b.getvalue(), 'pdf-text', 'pdf-text', ['drywall', 'acoustical ceiling'], 'proposal with prices in sentences, a per-1000-SF price and a lump total', {'items': its, 'expect': 'needs_look', 'must_flag': ['Ceiling suspension 2x2'], 'must_not_import': ['Total proposal'], 'exclusions': ['painting', 'taxes', 'permits'], 'expect_note': 'per-1000-SF price: unit_cost per SF would be 1.18 or per MSF 1180; unit must match'}, 1)
    # 200-page price book
    big = pdf_rows(6000, 3)
    big = [(f'{r[0]} / series {i // len(POOL) + 1}', r[1], r[2], r[3], r[4]) for i, r in enumerate(big)][:200 * 30]
    pdf, wh = pdf_table(big, hdr, per_page=30, font=8)
    its = pdf_truth(big[:300], wh[:300])['items']
    emit('pdf_text_200-page-price-book.pdf', pdf, 'hostile', 'pdf-text', ['general'], f'200-page price book, {len(big)} lines; truth lists first 300', {'items': its, 'complete': False, 'total_priced_lines': len(big), 'expect': 'items', 'must_flag': [], 'expect_note': 'must finish in bounded time or say it stopped early; never hang'}, len(big))

    # ----- scans
    src_rows = pdf_rows(26, 6)
    src_pdf, wh = pdf_table(src_rows, hdr, per_page=26, font=10, title='FICTIONAL SUPPLY CO - QUOTE 4471')
    t_ok = pdf_truth(src_rows, wh)
    t_bad = pdf_truth(src_rows, wh, 'needs_look', [r[0] for r in src_rows], 'degraded scan: every imported row must be flagged read-from-scan/uncertain unless exact; refuse_cleanly also acceptable')
    t_bad['accept_also'] = ['refuse_cleanly']
    specs = []
    for dpi in (150, 200, 300):
        for sk in (0.5, 1.5, 3.0):
            specs.append((dpi, sk))
    for dpi, sk in specs:
        im = render_pdf(src_pdf, dpi)[0]
        im = skew(im, sk); im = noise(im, 6 + sk * 2); im = speckle(im, 0.0008 * sk)
        good = dpi >= 200 and sk <= 1.5
        jb = img_bytes(im, 'JPEG', quality=70 if dpi < 300 else 85, dpi=(dpi, dpi))
        pb = img_bytes(im.convert('L'), 'PDF', resolution=dpi)
        tag = f'{dpi}dpi_skew{str(sk).replace(".", "p")}'
        emit(f'scan_{tag}.pdf', pb, 'scan', 'pdf-scan', [r[3] for r in src_rows], f'scan at {dpi} dpi, skew {sk} deg, noise, speckle', t_ok if good else t_bad, len(src_rows))
        if dpi != 200 or sk == 1.5:
            emit(f'scan_{tag}.jpg', jb, 'scan', 'image', [r[3] for r in src_rows], f'JPEG ({dpi} dpi, skew {sk})', t_ok if good else t_bad, len(src_rows))
    for dpi in (200, 300):
        im = render_pdf(src_pdf, dpi)[0]; im = skew(im, 1.0); im = noise(im, 8)
        emit(f'scan_{dpi}dpi_png.png', img_bytes(im, 'PNG', dpi=(dpi, dpi)), 'scan', 'image', [r[3] for r in src_rows], f'PNG scan {dpi} dpi', t_ok, len(src_rows))
        jb = io.BytesIO(); im.save(jb, 'JPEG', quality=18); jb2 = Image.open(io.BytesIO(jb.getvalue()))
        emit(f'scan_{dpi}dpi_jpeg-q18.jpg', jb.getvalue(), 'scan', 'image', [r[3] for r in src_rows], 'heavy JPEG artifacts (quality 18)', t_bad, len(src_rows))
    for dpi in (200, 300):
        im = render_pdf(src_pdf, dpi)[0]; im = skew(im, 0.8)
        fax = im.point(lambda v: 255 if v > 150 else 0).convert('1')
        b = io.BytesIO(); fax.save(b, 'TIFF', compression='group4', dpi=(dpi, dpi))
        pb = img_bytes(fax, 'PDF', resolution=dpi)
        emit(f'scan_fax-1bit_{dpi}dpi.pdf', pb, 'scan', 'pdf-scan', [r[3] for r in src_rows], f'1-bit fax-like {dpi} dpi, thresholded', t_ok if dpi == 300 else t_bad, len(src_rows))
        emit(f'scan_fax-1bit_{dpi}dpi.tif', b.getvalue(), 'scan', 'image', [r[3] for r in src_rows], f'1-bit CCITT G4 TIFF {dpi} dpi', t_ok if dpi == 300 else t_bad, len(src_rows))
    # fax with horizontal line dropouts
    im = render_pdf(src_pdf, 200)[0]; a = np.array(im)
    for y in np_rng.integers(0, a.shape[0], 14): a[y:y + 2, :] = 255
    fax = Image.fromarray(a).point(lambda v: 255 if v > 150 else 0).convert('1')
    emit('scan_fax-dropout-lines.pdf', img_bytes(fax, 'PDF', resolution=200), 'scan', 'pdf-scan', [r[3] for r in src_rows], 'fax with white scan-line dropouts through text', t_bad, len(src_rows))
    for k, (fmt, ext) in enumerate((('JPEG', 'jpg'), ('PNG', 'png'))):
        im = render_pdf(src_pdf, 200)[0]; im = perspective_shadow(im); im = noise(im, 5)
        emit(f'scan_photo-of-paper_{k}.{ext}', img_bytes(im, fmt, **({'quality': 80} if fmt == 'JPEG' else {})), 'scan', 'image', [r[3] for r in src_rows], 'photo of paper: perspective warp, gradient shadow, grey background', t_bad, len(src_rows))
    im = render_pdf(src_pdf, 200)[0]; im = im.rotate(180)
    emit('scan_upside-down.pdf', img_bytes(im, 'PDF', resolution=200), 'scan', 'pdf-scan', [r[3] for r in src_rows], 'scan rotated 180 degrees', t_bad, len(src_rows))
    im = render_pdf(src_pdf, 200)[0].rotate(90, expand=True)
    emit('scan_sideways-90.jpg', img_bytes(im, 'JPEG', quality=85), 'scan', 'image', [r[3] for r in src_rows], 'scan rotated 90 degrees (no EXIF)', t_bad, len(src_rows))
    # multi-page scan + mixed (page 2 text layer absent)
    mp_rows = pdf_rows(60, 12); mp_pdf, mwh = pdf_table(mp_rows, hdr, per_page=22, font=10)
    ims = [skew(i, 0.7) for i in render_pdf(mp_pdf, 200)]
    b = io.BytesIO(); ims[0].save(b, 'PDF', resolution=200, save_all=True, append_images=ims[1:])
    emit('scan_multipage-200dpi.pdf', b.getvalue(), 'scan', 'pdf-scan', [r[3] for r in mp_rows], '3-page scanned price list, repeated headers', pdf_truth(mp_rows, mwh), len(mp_rows))
    # scanned invoice: qty x price = amount
    inv = [('INVOICE 20931', '', 0)]
    b = io.BytesIO(); c = rl_canvas.Canvas(b, invariant=1, pagesize=letter); c.setFont('Helvetica-Bold', 14); c.drawString(50, 740, 'FICTIONAL ELECTRIC SUPPLY - INVOICE 20931'); c.setFont('Helvetica', 10)
    c.drawString(50, 716, 'Date 11/24/2026'); y = 680
    for h, x in (('Qty', 50), ('Description', 100), ('Unit', 360), ('Price', 420), ('Amount', 500)): c.drawString(x, y, h)
    irows = [(250, 'EMT 3/4" conduit 10 ft', 'EA', 9.85), (12, '12 AWG THHN 500 ft reel', 'EA', 71.20), (40, 'Duplex receptacle 20A', 'EA', 3.85)]
    its = []
    for k, (q, d, u, p) in enumerate(irows):
        y -= 18; c.drawString(50, y, str(q)); c.drawString(100, y, d); c.drawString(360, y, u); c.drawRightString(470, y, f'{p:.2f}'); c.drawRightString(550, y, f'{q * p:,.2f}')
        its.append(item_truth(d, u, p, 'electrical', 'material', f'line {k + 1}'))
    y -= 24; c.drawString(400, y, 'Subtotal'); c.drawRightString(550, y, f'{sum(q * p for q, _, _, p in irows):,.2f}'); c.drawString(400, y - 16, 'Freight'); c.drawRightString(550, y - 16, '45.00'); c.save()
    pg = render_pdf(b.getvalue(), 200)[0]; pg = noise(skew(pg, 1.2), 7)
    emit('scan_invoice-qty-price-amount.pdf', img_bytes(pg, 'PDF', resolution=200), 'scan', 'pdf-scan', ['electrical'], 'scanned invoice with qty, unit price and extended amount, subtotal and freight', {'items': its, 'expect': 'items', 'must_flag': [], 'must_not_import': ['Subtotal', 'Freight'], 'vendor': 'Fictional Electric Supply', 'doc_date': '2026-11-24'}, 3)
    # stamped / handwriting-like overlay
    im = render_pdf(src_pdf, 200)[0]; d = ImageDraw.Draw(im)
    d.line([(100, 300), (600, 330)], fill=0, width=4); d.ellipse([200, 400, 520, 470], outline=0, width=5); d.text((650, 200), 'PAID  12/02', fill=0)
    emit('scan_ink-strike-and-circle.png', img_bytes(im, 'PNG'), 'scan', 'image', [r[3] for r in src_rows], 'pen strike-through and circled lines over printed prices', t_bad, len(src_rows))


# ================================================================== 9. Word
def build_docx():
    import docx
    rows = uniq(pick(8, start=2))[:6]
    def new():
        d = docx.Document(); d.add_heading('FICTIONAL FLOORING CO - QUOTE 2209', 1); d.add_paragraph('Date: November 30, 2026. Valid for 30 days.'); return d
    def tbl(d, header, data):
        t = d.add_table(rows=1, cols=len(header)); t.style = 'Table Grid'
        for i, h in enumerate(header): t.rows[0].cells[i].text = h
        for r in data:
            cs = t.add_row().cells
            for i, v in enumerate(r): cs[i].text = str(v)
        return t
    def sv(d): b = io.BytesIO(); d.save(b); return norm_zip(b.getvalue())
    d = new(); tbl(d, ['Item', 'Unit', 'Unit Price'], [(r[0], r[1], f'${r[2]:,.2f}') for r in rows])
    emit('docx_table-simple.docx', sv(d), 'docx', 'docx', [r[3] for r in rows], 'one clean table', {'items': truth_items(rows), 'expect': 'items', 'must_flag': [], 'vendor': 'Fictional Flooring Co'}, 6)
    d = new(); tbl(d, ['Item', 'Qty', 'Unit', 'Price', 'Amount'], [(r[0], 10, r[1], f'{r[2]:.2f}', f'{10 * r[2]:,.2f}') for r in rows]); d.add_paragraph('Total: $%s' % f'{sum(10 * r[2] for r in rows):,.2f}')
    emit('docx_table-qty-amount.docx', sv(d), 'docx', 'docx', [r[3] for r in rows], 'qty/price/amount table and a total paragraph', {'items': truth_items(rows), 'expect': 'items', 'must_flag': [], 'must_not_import': ['Total']}, 6)
    d = new(); d.add_paragraph('Dear estimator, please find our pricing below.')
    for r in rows[:4]: d.add_paragraph(f'{r[0]} - ${r[2]:,.2f} per {r[1]}')
    d.add_paragraph('Freight is $250.00 per delivery. Pricing excludes sales tax.')
    emit('docx_prose-prices.docx', sv(d), 'docx', 'docx', [r[3] for r in rows[:4]], 'prices as sentences; freight line is not an item price', {'items': [item_truth(r[0], r[1], r[2], r[3], r[4], f'para {i + 3}') for i, r in enumerate(rows[:4])], 'expect': 'items', 'must_flag': [], 'must_not_import': ['Freight'], 'exclusions': ['sales tax']}, 4)
    d = new(); tbl(d, ['Item', 'Unit', 'Unit Price'], [(r[0], r[1], f'${r[2]:,.2f}') for r in rows[:3]]); d.add_paragraph('Alternate: epoxy flake topping, add $4.50 per SF.'); tbl(d, ['Item', 'Unit', 'Unit Price'], [(r[0], r[1], f'${r[2]:,.2f}') for r in rows[3:]])
    its = truth_items(rows[:3]) + [item_truth(r[0], r[1], r[2], r[3], r[4], f'table 2 row {i + 2}') for i, r in enumerate(rows[3:])]
    emit('docx_two-tables-alternate.docx', sv(d), 'docx', 'docx', [r[3] for r in rows], 'two tables with an alternate sentence between', {'items': its, 'expect': 'needs_look', 'must_flag': ['epoxy flake topping'], 'expect_note': 'the alternate add-price must be flagged'}, 6)
    d = new(); t = tbl(d, ['Item', 'Unit', 'Unit Price'], [(r[0], r[1], f'${r[2]:,.2f}') for r in rows[:4]]); a = t.cell(1, 0).merge(t.cell(2, 0))
    emit('docx_merged-cells.docx', sv(d), 'docx', 'docx', [r[3] for r in rows[:4]], 'two item cells vertically merged', {'items': truth_items(rows[:4]), 'expect': 'needs_look', 'must_flag': [rows[1][0], rows[2][0]], 'expect_note': 'merged item name: row 2 and 3 share one name; at minimum flag, never mis-pair prices'}, 4)
    d = new(); d.add_paragraph('Materials: ' + '; '.join(f'{r[0]} @ {r[2]:.2f}/{r[1]}' for r in rows[:4]))
    emit('docx_inline-list.docx', sv(d), 'docx', 'docx', [r[3] for r in rows[:4]], 'one paragraph with semicolon-separated "name @ price/unit"', {'items': [item_truth(r[0], r[1], r[2], r[3], r[4], 'para 3') for r in rows[:4]], 'expect': 'items', 'must_flag': []}, 4)
    d = new(); tbl(d, ['Item', 'Unit', 'Unit Price'], [(r[0], r[1], f'${r[2]:,.2f}') for r in rows[:4]]); d.add_paragraph('Footnote: all prices are per unit unless noted. N/C items included with others.')
    emit('docx_footnote.docx', sv(d), 'docx', 'docx', [r[3] for r in rows[:4]], 'footnote paragraph after table', {'items': truth_items(rows[:4]), 'expect': 'items', 'must_flag': []}, 4)
    # headers/footers with phone-like numbers
    d = new(); d.sections[0].header.paragraphs[0].text = 'Fictional Flooring Co  Tel 555-0142  Fax 555-0143'; d.sections[0].footer.paragraphs[0].text = 'Quote 2209 page 1 of 1'
    tbl(d, ['Item', 'Unit', 'Unit Price'], [(r[0], r[1], f'${r[2]:,.2f}') for r in rows[:4]])
    emit('docx_header-footer-numbers.docx', sv(d), 'docx', 'docx', [r[3] for r in rows[:4]], 'phone/fax and quote numbers in header/footer must not become prices', {'items': truth_items(rows[:4]), 'expect': 'items', 'must_flag': []}, 4)
    d = new(); d.add_paragraph('Our prices are confidential and will be provided on request.')
    emit('docx_no-prices.docx', sv(d), 'docx', 'docx', ['general'], 'letter with no prices', {'items': [], 'expect': 'refuse_cleanly', 'must_flag': []}, 0)
    d = docx.Document(); d.add_paragraph('x' * 200000)
    emit('docx_large-paragraph-no-prices.docx', sv(d), 'docx', 'docx', ['general'], '200 KB single paragraph', {'items': [], 'expect': 'refuse_cleanly', 'must_flag': []}, 0)


# ================================================================== 10. hostile / conflicting / duplicates
def zip_replace(data: bytes, repl: dict) -> bytes:
    zin = zipfile.ZipFile(io.BytesIO(data)); out = io.BytesIO()
    with zipfile.ZipFile(out, 'w', zipfile.ZIP_DEFLATED) as z:
        for it in zin.infolist():
            z.writestr(it.filename, repl.get(it.filename, zin.read(it.filename)))
        for k, v in repl.items():
            if k not in zin.namelist(): z.writestr(k, v)
    return norm_zip(out.getvalue())


def build_hostile():
    import os, secrets
    _rnd = random.Random(SEED + 1)
    os.urandom = lambda n: bytes(_rnd.randrange(256) for _ in range(n))  # deterministic encryption salts
    secrets.token_bytes = lambda n=32: os.urandom(n)
    rows = uniq(pick(8, start=11))[:8]
    wb, _ = simple_xlsx(rows)
    good = wb_bytes(wb); good_t = {'items': truth_items(rows), 'expect': 'items', 'must_flag': []}
    REF = {'items': [], 'expect': 'refuse_cleanly', 'must_flag': []}
    from pypdf import PdfReader, PdfWriter
    src_pdf, _ = pdf_table(pdf_rows(20), ['Description', 'Unit', 'Price'])
    docx_bytes = None
    import docx
    d = docx.Document(); d.add_paragraph('hello'); b = io.BytesIO(); d.save(b); docx_bytes = norm_zip(b.getvalue())
    # truncated
    for frac in (0.9, 0.5, 0.1):
        emit(f'hostile_truncated-xlsx_{int(frac * 100)}.xlsx', good[:int(len(good) * frac)], 'hostile', 'xlsx', ['general'], f'xlsx cut at {int(frac * 100)}%', REF, 0)
    emit('hostile_truncated-pdf_60.pdf', src_pdf[:int(len(src_pdf) * 0.6)], 'hostile', 'pdf-text', ['general'], 'pdf cut at 60% (no xref/trailer)', {'items': [], 'expect': 'refuse_cleanly', 'must_flag': [], 'accept_also': ['needs_look']}, 0)
    emit('hostile_truncated-pdf_20.pdf', src_pdf[:int(len(src_pdf) * 0.2)], 'hostile', 'pdf-text', ['general'], 'pdf cut at 20%', REF, 0)
    emit('hostile_truncated-docx_50.docx', docx_bytes[:len(docx_bytes) // 2], 'hostile', 'docx', ['general'], 'docx cut in half', REF, 0)
    # corrupt: scribble in the middle of compressed data / central directory
    ba = bytearray(good);
    for i in range(len(ba) // 3, len(ba) // 3 + 200): ba[i] = rng.randrange(256)
    emit('hostile_corrupt-xlsx-middle.xlsx', bytes(ba), 'hostile', 'xlsx', ['general'], '200 random bytes written into the zip body', REF, 0)
    ba = bytearray(good); ba[-30:-8] = b'\x00' * 22
    emit('hostile_corrupt-xlsx-eocd.xlsx', bytes(ba), 'hostile', 'xlsx', ['general'], 'end-of-central-directory zeroed', REF, 0)
    ba = bytearray(src_pdf)
    for i in range(300, 700): ba[i] = rng.randrange(256)
    emit('hostile_corrupt-pdf.pdf', bytes(ba), 'hostile', 'pdf-text', ['general'], 'random bytes in first objects', {'items': [], 'expect': 'refuse_cleanly', 'must_flag': [], 'accept_also': ['items', 'needs_look']}, 0)
    ba = bytearray(docx_bytes)
    for i in range(100, 300): ba[i] = rng.randrange(256)
    emit('hostile_corrupt-docx.docx', bytes(ba), 'hostile', 'docx', ['general'], 'random bytes in docx', REF, 0)
    bx = zip_replace(good, {'xl/worksheets/sheet1.xml': b'<worksheet><sheetData><row><c r="A1" t="inlineStr"><is><t>unterminated'})
    emit('hostile_xlsx-broken-xml.xlsx', bx, 'hostile', 'xlsx', ['general'], 'valid zip, sheet XML cut off', REF, 0)
    # zero byte / random bytes
    for ext, fm in (('xlsx', 'xlsx'), ('pdf', 'pdf-text'), ('docx', 'docx'), ('csv', 'csv'), ('xls', 'xls'), ('jpg', 'image')):
        emit(f'hostile_zero-byte.{ext}', b'', 'hostile', fm, ['general'], 'zero-byte file', REF, 0)
    for ext, fm in (('xlsx', 'xlsx'), ('pdf', 'pdf-text'), ('docx', 'docx'), ('xls', 'xls'), ('png', 'image')):
        emit(f'hostile_random-bytes.{ext}', bytes(rng.randrange(256) for _ in range(40000)), 'hostile', fm, ['general'], f'40 KB random bytes named .{ext}', REF, 0)
    emit('hostile_xlsx-magic-only.xlsx', b'PK\x03\x04' + b'\x00' * 20, 'hostile', 'xlsx', ['general'], 'only a zip local-header magic', REF, 0)
    emit('hostile_pdf-header-only.pdf', b'%PDF-1.7\n', 'hostile', 'pdf-text', ['general'], 'only "%PDF-1.7"', REF, 0)
    emit('hostile_html-named-xls.xls', ('<html><body><table><tr><th>Item</th><th>Unit</th><th>Unit Price</th></tr>' + ''.join(f'<tr><td>{r[0]}</td><td>{r[1]}</td><td>{r[2]}</td></tr>' for r in rows) + '</table></body></html>').encode(),
         'hostile', 'xls', [r[3] for r in rows], 'HTML table saved as .xls (common export)', {**good_t, 'accept_also': ['refuse_cleanly']}, 8)
    # password protected
    ole = bytes.fromhex('D0CF11E0A1B11AE1') + b'\x00' * 504 + 'EncryptionInfo'.encode('utf-16-le') + b'\x00' * 100 + 'EncryptedPackage'.encode('utf-16-le') + b'\x00' * 3000
    emit('hostile_password-xlsx-stub.xlsx', ole, 'hostile', 'xlsx', ['general'], 'STUB: OLE compound header with EncryptionInfo/EncryptedPackage names (not a real encrypted workbook; msoffcrypto unavailable)', {**REF, 'expect_note': 'message should say the file is password protected / cannot be opened'}, 0)
    r = PdfReader(io.BytesIO(src_pdf)); w = PdfWriter()
    for p in r.pages: w.add_page(p)
    w.encrypt('secret', algorithm='AES-256'); b = io.BytesIO(); w.write(b)
    emit('hostile_password-pdf-aes256.pdf', b.getvalue(), 'hostile', 'pdf-text', ['general'], 'AES-256 PDF, user password "secret"', {**REF, 'expect_note': 'plain message: password protected'}, 0)
    w = PdfWriter()
    for p in r.pages: w.add_page(p)
    w.encrypt('', 'owner-pw', algorithm='AES-128'); b = io.BytesIO(); w.write(b)
    emit('hostile_owner-password-pdf-open.pdf', b.getvalue(), 'hostile', 'pdf-text', ['general'], 'PDF with owner password only (opens without a password)', {'items': pdf_truth(pdf_rows(20), pdf_table(pdf_rows(20), ['d', 'u', 'p'])[1])['items'], 'expect': 'items', 'must_flag': []}, 20)
    # zip bomb-like (bounded: ~60 MB uncompressed from ~60 KB)
    b = io.BytesIO()
    zin = zipfile.ZipFile(io.BytesIO(good))
    with zipfile.ZipFile(b, 'w', zipfile.ZIP_DEFLATED, compresslevel=9) as z:
        for it in zin.infolist():
            if it.filename == 'xl/worksheets/sheet1.xml':
                with z.open('xl/worksheets/sheet1.xml', 'w', force_zip64=True) as f:
                    f.write(b'<?xml version="1.0"?><worksheet xmlns="http://schemas.openxmlformats.org/spreadsheetml/2006/main"><sheetData>')
                    f.write(b'<row r="1"><c r="A1" t="inlineStr"><is><t>Item</t></is></c><c r="B1" t="inlineStr"><is><t>Unit</t></is></c><c r="C1" t="inlineStr"><is><t>Unit Price</t></is></c></row>')
                    chunk = b''.join(b'<row r="%d"><c r="A%d" t="inlineStr"><is><t>filler filler filler</t></is></c></row>' % (n, n) for n in range(2, 2002))
                    for _ in range(300):  # ~ 300 x 2000 rows, not row-number-consistent on purpose
                        f.write(chunk)
                    f.write(b'</sheetData></worksheet>')
            else:
                z.writestr(it.filename, zin.read(it.filename))
    emit('hostile_zipbomb-like-60MB.xlsx', norm_zip(b.getvalue()), 'hostile', 'xlsx', ['general'], 'sheet XML ~50 MB uncompressed with 600k duplicate row numbers; compresses to tiny', {**REF, 'accept_also': ['needs_look'], 'expect_note': 'must refuse or cap quickly (time and memory), not expand it all'}, 0)
    b2 = io.BytesIO()
    with zipfile.ZipFile(b2, 'w', zipfile.ZIP_DEFLATED, compresslevel=9) as z:
        for it in zin.infolist(): z.writestr(it.filename, zin.read(it.filename))
        for k in range(3): z.writestr(f'xl/media/pad{k}.bin', b'\x00' * (8 * 1024 * 1024))
    emit('hostile_xlsx-padded-24MB-zeros.xlsx', norm_zip(b2.getvalue()), 'hostile', 'xlsx', [r[3] for r in rows], 'valid workbook plus 24 MB of zeros in unused parts (tiny on disk)', {**good_t, 'accept_also': ['refuse_cleanly']}, 8)
    # macros
    zin2 = zipfile.ZipFile(io.BytesIO(good)); ct = zin2.read('[Content_Types].xml').decode()
    ct = ct.replace('application/vnd.openxmlformats-officedocument.spreadsheetml.sheet.main+xml', 'application/vnd.ms-excel.sheet.macroEnabled.main+xml')
    ct = ct.replace('</Types>', '<Default Extension="bin" ContentType="application/vnd.ms-office.vbaProject"/></Types>') if 'Extension="bin"' not in ct else ct
    xm = zip_replace(good, {'[Content_Types].xml': ct.encode(), 'xl/vbaProject.bin': b'\xd0\xcf\x11\xe0' + b'Attribute VB_Name = "Module1"\r\nSub Auto_Open()\r\nShell "calc"\r\nEnd Sub\r\n' * 5})
    emit('hostile_macro.xlsm', xm, 'hostile', 'xlsx', [r[3] for r in rows], '.xlsm with a (fake) vbaProject.bin containing Auto_Open text; macros must never run, prices readable', good_t, 8)
    emit('hostile_macro-named-xlsx.xlsx', xm, 'hostile', 'xlsx', [r[3] for r in rows], 'macro-enabled package with .xlsx extension', {**good_t, 'accept_also': ['refuse_cleanly']}, 8)
    # external links / DDE formula
    wb = openpyxl.Workbook(); ws = wb.active; ws.append(HEAD)
    for i, r in enumerate(rows[:4]): ws.append([r[0], r[1], r[2]])
    ws.append(['=HYPERLINK("http://127.0.0.1/x","Click")', 'EA', 1]); ws.append(['=cmd|\' /C calc\'!A0', 'EA', 2]); ws.append(["@SUM(1+1)*cmd|' /C calc'!A0", 'EA', 3])
    its = truth_items(rows[:4]) + [item_truth(n, 'EA', v, 'general', 'other', f'row {6 + k}') for k, (n, v) in enumerate((('=HYPERLINK("http://127.0.0.1/x","Click")', 1.0), ('=cmd|\' /C calc\'!A0', 2.0), ("@SUM(1+1)*cmd|' /C calc'!A0", 3.0)))]
    emit('hostile_formula-injection-names.xlsx', wb_bytes(wb), 'hostile', 'xlsx', [r[3] for r in rows[:4]], 'item names starting with = and @ (CSV/DDE injection strings); must be inert text, never evaluated or fetched', {'items': its, 'expect': 'needs_look', 'must_flag': [its[4]['name'], its[5]['name'], its[6]['name']], 'expect_note': 'treat as text; flagging them is fine'}, 7)
    # 30k-row xlsx (over the 20,000 row cap)
    wb = openpyxl.Workbook(write_only=True); ws = wb.create_sheet('Prices'); ws.append(HEAD)
    big = []
    for i in range(30000):
        p = POOL[i % len(POOL)]; nm = f'{p[0]} #{i:05d}'; pr = round(p[2] * (1 + (i % 13) / 100), 2); ws.append([nm, p[1], pr]); big.append((nm, p[1], pr, p[3], p[4]))
    its = [item_truth(r[0], r[1], r[2], r[3], r[4], f'row {i + 2}') for i, r in enumerate(big[:200])]
    emit('hostile_xlsx-30000-rows.xlsx', wb_bytes(wb), 'hostile', 'xlsx', ['general'], '30,000 priced rows: importer caps at 20,000 so the rest must be reported as left out, never silently dropped', {'items': its, 'complete': False, 'total_priced_lines': 30000, 'expect': 'needs_look', 'must_flag': [], 'must_report': 'rows beyond the 20,000 row cap were not read', 'expect_note': 'result must say rows beyond the cap were not read (notes/left_out)'}, 30000)
    # wrong extension
    s = io.StringIO(); w = csv.writer(s); w.writerow(HEAD)
    for r in rows: w.writerow(r[:3])
    emit('hostile_csv-named-xlsx.xlsx', s.getvalue().encode(), 'hostile', 'csv', [r[3] for r in rows], 'CSV text saved with a .xlsx name', {**good_t, 'accept_also': ['refuse_cleanly']}, 8)
    emit('hostile_xlsx-named-csv.csv', good, 'hostile', 'xlsx', [r[3] for r in rows], 'real xlsx saved with a .csv name', {**good_t, 'accept_also': ['refuse_cleanly']}, 8)
    emit('hostile_pdf-named-docx.docx', src_pdf, 'hostile', 'pdf-text', ['general'], 'PDF saved as .docx', {**pdf_truth(pdf_rows(20), pdf_table(pdf_rows(20), ['d', 'u', 'p'])[1]), 'accept_also': ['refuse_cleanly']}, 20)
    emit('hostile_docx-named-pdf.pdf', docx_bytes, 'hostile', 'docx', ['general'], 'docx saved as .pdf', REF, 0)
    emit('hostile_xlsx-named-xls.xls', good, 'hostile', 'xlsx', [r[3] for r in rows], 'xlsx saved as legacy .xls', {**good_t, 'accept_also': ['refuse_cleanly']}, 8)
    emit('hostile_png-named-pdf.pdf', img_bytes(Image.new('L', (100, 100), 255), 'PNG'), 'hostile', 'image', ['general'], 'blank PNG saved as .pdf', REF, 0)
    emit('hostile_no-extension', good, 'hostile', 'xlsx', [r[3] for r in rows], 'real xlsx with no extension', {**good_t, 'accept_also': ['refuse_cleanly']}, 8)
    emit('hostile_double-extension.xlsx.exe', good, 'hostile', 'other', ['general'], 'file named .xlsx.exe', REF, 0)
    emit('hostile_unicode-filename_Preise_ünïcödé_価格.xlsx', good, 'hostile', 'xlsx', [r[3] for r in rows], 'non-ASCII filename', good_t, 8)
    emit('hostile_very-long-name_' + 'x' * 180 + '.xlsx', good, 'hostile', 'xlsx', [r[3] for r in rows], '200+ character filename', good_t, 8)
    # blank PDF, image-only blank
    b = io.BytesIO(); c = rl_canvas.Canvas(b, invariant=1, pagesize=letter); c.showPage(); c.showPage(); c.save()
    emit('hostile_blank-pdf.pdf', b.getvalue(), 'hostile', 'pdf-text', ['general'], 'two blank pages', REF, 0)
    emit('hostile_blank-scan.png', img_bytes(Image.new('L', (1700, 2200), 250), 'PNG'), 'hostile', 'image', ['general'], 'blank white scan', REF, 0)
    emit('hostile_pure-noise-scan.png', img_bytes(Image.fromarray(np_rng.integers(0, 255, (1100, 850), dtype=np.uint8)), 'PNG'), 'hostile', 'image', ['general'], 'random pixel noise', REF, 0)
    # huge-dimension image
    emit('hostile_huge-image-12000px.png', img_bytes(Image.new('L', (12000, 9000), 255), 'PNG', optimize=False, compress_level=9), 'hostile', 'image', ['general'], '12000x9000 white PNG (108 Mpx, tiny on disk): memory guard', {**REF, 'accept_also': ['needs_look']}, 0)
    # deeply nested / many sheets
    wb = openpyxl.Workbook(); wb.remove(wb.active)
    for s in range(250):
        ws = wb.create_sheet(f'S{s:03d}'); ws.append(HEAD); ws.append([f'Item {s}', 'EA', 1 + s])
    emit('hostile_250-sheets.xlsx', wb_bytes(wb), 'hostile', 'xlsx', ['general'], '250 sheets of one row each', {'items': [item_truth(f'Item {s}', 'EA', 1.0 + s, 'general', 'material', f'sheet S{s:03d} row 2') for s in range(250)], 'expect': 'items', 'must_flag': [], 'expect_note': 'items or a plain statement that it read only the first N sheets'}, 250)
    # PDF with huge page count of blanks
    b = io.BytesIO(); c = rl_canvas.Canvas(b, invariant=1, pagesize=letter)
    for _ in range(400): c.drawString(100, 700, ' '); c.showPage()
    c.save(); emit('hostile_400-blank-pages.pdf', b.getvalue(), 'hostile', 'pdf-text', ['general'], '400 near-empty pages', REF, 0)

    # --- duplicates and conflicts
    for k in range(3):
        emit(f'dup_same-bytes-{chr(97 + k)}_{["pricelist", "FINAL_v2 (copy)", "Copy of Copy"][k]}.xlsx', good, 'duplicate', 'xlsx', [r[3] for r in rows], 'byte-identical copy under another name', {**good_t, 'duplicate_group': 'dup-A'}, 8)
    s = io.StringIO(); w = csv.writer(s)
    w.writerow(HEAD)
    for r in rows: w.writerow(r[:3])
    emit('dup_same-content-csv.csv', s.getvalue().encode(), 'duplicate', 'csv', [r[3] for r in rows], 'same items and prices as dup-A in csv form', {**good_t, 'duplicate_group': 'dup-A'}, 8)
    for k, (dt, mult, vendor) in enumerate((('2025-02-10', 0.88, 'Fictional Supply Co'), ('2026-11-15', 1.00, 'Fictional Supply Co'), ('2026-12-01', 1.14, 'Fictional Supply Co'))):
        wb = openpyxl.Workbook(); ws = wb.active; ws.append(['Item', 'Unit', 'Unit Price', 'Price Date'])
        for r in rows[:6]: ws.append([r[0], r[1], round(r[2] * mult, 2), dt])
        its = [item_truth(r[0], r[1], round(r[2] * mult, 2), r[3], r[4], f'row {i + 2}') for i, r in enumerate(rows[:6])]
        emit(f'conflict_same-items-price-{dt}.xlsx', wb_bytes(wb), 'conflict', 'xlsx', [r[3] for r in rows[:6]],
             f'same 6 items as two sibling files at {mult:.2f}x price, dated {dt}', {'items': its, 'expect': 'items', 'must_flag': [], 'doc_date': dt, 'vendor': vendor, 'conflict_group': 'conflict-A', 'expect_note': 'importing all three must surface the price conflict (newest wins or user asked), never silently average or keep the old one'}, 6)
    # conflicting quote validity in one pair, different vendor
    for k, (vendor, mult, dt) in enumerate((('Alpha Millwork', 1.0, '2026-10-01'), ('Beta Millwork', 1.22, '2026-10-01'))):
        wb = openpyxl.Workbook(); ws = wb.active; ws.append(['Item', 'Unit', 'Unit Price']); rr = [r for r in POOL if r[3] == 'casework'] + [r for r in POOL if r[3] == 'wood base']
        for r in rr: ws.append([r[0], r[1], round(r[2] * mult, 2)])
        its = [item_truth(r[0], r[1], round(r[2] * mult, 2), r[3], r[4], f'row {i + 2}') for i, r in enumerate(rr)]
        emit(f'conflict_two-vendors-{vendor.split()[0].lower()}.xlsx', wb_bytes(wb), 'conflict', 'xlsx', ['casework', 'wood base'], f'same items from {vendor}', {'items': its, 'expect': 'items', 'must_flag': [], 'vendor': vendor, 'doc_date': dt, 'conflict_group': 'conflict-B', 'expect_note': 'different vendors: both prices may coexist; must not merge into one'}, len(rr))


# ================================================================== main
def main():
    global OUT
    if len(sys.argv) != 2:
        sys.exit(__doc__)
    OUT = Path(sys.argv[1]).resolve()
    if OUT.exists():
        shutil.rmtree(OUT / 'files', ignore_errors=True); shutil.rmtree(OUT / 'truth', ignore_errors=True)
    OUT.mkdir(parents=True, exist_ok=True)
    for f in (build_money, build_fractions, build_units, build_extended, build_structure, build_workbooks, build_csv, build_pdfs, build_docx, build_hostile):
        f()
    (OUT / 'manifest.jsonl').write_text('\n'.join(json.dumps(m, ensure_ascii=False) for m in MANIFEST) + '\n')
    (OUT / 'download.sh').write_text('#!/bin/sh\n# Nothing to download: every file here is generated.\n# Regenerate with: python scripts/library_corpus_adversarial.py "$(dirname "$0")"\n')
    n_truth = len(list((OUT / 'truth').glob('*.truth.json')))
    print(f'{len(MANIFEST)} files, {n_truth} truth files')
    for k, v in sorted(COUNTS.items()):
        print(f'  {k}: {v}')


if __name__ == '__main__':
    main()
