"""Value-only customer library readers; no spreadsheet code or formula evaluation."""
from __future__ import annotations

import csv
import io
import json
import re
import time
import unicodedata
from dataclasses import dataclass, field
from pathlib import Path

import company_library as lib

MISSING = object()


def fold(value) -> str:
    """Lower-case text without accents, so "Código", "Descripción" and "Préço" read as "codigo", "descripcion", "preco":
    a header written in Spanish, French or Portuguese matches the same words with or without its accents."""
    text = unicodedata.normalize('NFKD', str(value).lower())
    return ''.join(c for c in text if not unicodedata.combining(c))
CELL_ERRORS = {'#VALUE!', '#REF!', '#DIV/0!', '#NAME?', '#N/A', '#NUM!', '#NULL!'}
IMAGE_SUFFIXES = ('.png', '.jpg', '.jpeg', '.webp', '.tif', '.tiff', '.bmp', '.gif', '.heic', '.heif')
HEIC_SUFFIXES = ('.heic', '.heif')   # iPhone photos: converted to JPEG by the operating system's own decoder


@dataclass
class Table:
    headers: list
    rows: list[tuple[int, list]]
    percent_cells: set[tuple[int, int]] = field(default_factory=set)
    text_cells: dict[tuple[int, int], str] = field(default_factory=dict)
    sheets: list[str] = field(default_factory=list)
    sheet: str | None = None
    header_row: int = 1
    reader: dict | None = None
    cell_metadata: dict = field(default_factory=dict)
    warnings: list[str] = field(default_factory=list)
    # what the reader itself knows about a row, for the import review (costbook.preview): {row: {"left_out": why}}
    # for a row it would otherwise drop (a formula with no saved value, a line of a pasted quote with no price), and
    # {"ambiguous_price": note} / {"uncertain": note} for a row whose price it could not read with certainty
    row_flags: dict = field(default_factory=dict)
    source_format: str = ''


# Another product's own project files are not opened here (imports lane 2026-11-21): say what to export instead.
_EXPORT = ('{product} project files are not opened here. In {product}, export your {what} as CSV or Excel, then '
           'upload that file.')
NATIVE_TAKEOFF_FILES = {
    '.ost': _EXPORT.format(product='On-Screen Takeoff', what='takeoff or bid-item report'),
    '.pdfx': _EXPORT.format(product='Bluebeam Revu', what='Markups List (Markups > Summary)'),
    '.bax': _EXPORT.format(product='Bluebeam Revu', what='Markups List (Markups > Summary)'),
    '.bpx': _EXPORT.format(product='Bluebeam Revu', what='Markups List (Markups > Summary)'),
    '.xfdf': _EXPORT.format(product='Bluebeam Revu', what='Markups List (Markups > Summary)'),
    '.ptx': _EXPORT.format(product='PlanSwift', what='takeoff report'),
    '.job': _EXPORT.format(product='PlanSwift', what='takeoff report'),
}


def read(data, filename, *, kind, max_bytes, max_rows, sheet=None, header_row=1):
    if len(data) > max_bytes:
        raise lib.LibraryError(422, 'imports are limited to 10 MB')
    if not data:
        raise lib.LibraryError(422, 'empty import file')
    if type(header_row) is not int or not 1 <= header_row <= 1000:
        raise lib.LibraryError(422, 'header row must be an integer between 1 and 1000')
    suffix = Path(filename).suffix.lower()
    if sheet and suffix not in ('.xlsx', '.xlsm', '.ods', '.xls', '.xlsb', '.pdf', *IMAGE_SUFFIXES):
        raise lib.LibraryError(422, 'worksheet selection is only available for XLSX')
    if suffix == '.txt' and not _is_delimited(data, header_row):
        table = _pasted(data, max_rows)
    elif suffix in ('.csv', '.tsv', '.txt'):
        table = _delimited(data, suffix, header_row, max_rows)
    elif suffix == '.pdf' or suffix in IMAGE_SUFFIXES:
        table = _document(data, suffix, sheet, max_rows)
    elif suffix == '.json':
        if header_row != 1:
            raise lib.LibraryError(422, 'JSON imports do not have header rows')
        table = _json(data, kind, max_rows)
    elif suffix == '.xlsx':
        table = _xlsx(data, filename, sheet, header_row, max_rows)
    elif suffix in ('.ods', '.xlsm', '.xls', '.xlsb'):
        import legacy_spreadsheets
        packet = legacy_spreadsheets.read(data, filename, sheet=sheet, header_row=header_row, max_rows=max_rows)
        table = Table(packet['headers'], [(n, row) for n, row in packet['rows']],
                      percent_cells={tuple(cell) for cell in packet['percent_cells']},
                      text_cells={(r, c): text for r, c, text in packet['text_cells']},
                      sheets=packet['sheets'], sheet=packet['sheet'], header_row=header_row,
                      reader=packet['reader'], cell_metadata={(r, c): meta for r, c, meta in packet['cell_metadata']},
                      warnings=packet['warnings'])
    else:
        raise lib.LibraryError(422, NATIVE_TAKEOFF_FILES.get(suffix) or
                               'upload a spreadsheet (XLSX, XLS, ODS, CSV), a PDF price list, a photo of a quote '
                               'or pasted text')
    if len(table.headers) > 100:
        raise lib.LibraryError(422, 'imports are limited to 100 columns')
    table.headers = name_headers(table.headers)
    if table.headers is None:
        raise lib.LibraryError(422, 'each import column needs a unique non-empty header (ignoring case); if the sheet '
                                    'starts with a title or notes, set Header row to the row with the column names')
    if not table.rows:
        if table.row_flags and all('formula' in f.get('left_out', '') for f in table.row_flags.values()):
            raise lib.LibraryError(422, 'every row has formula cells with no saved value; open the file in Excel, save '
                                        'it, and import it again (or upload its values)')
        raise lib.LibraryError(422, 'import contains no data rows')
    return table


def name_headers(headers):
    """The column names an import shows and maps: a blank header in the middle of a real header row (a spacer column,
    or the part of a merged title the reader returns empty) is "Column N", a repeated one "Price (2)", and blank
    trailing columns are dropped. None when the row is no header at all (fewer than two names): the person picks the
    header row, as before."""
    names = [str(h if h is not None else '').strip() for h in headers]
    if not any(names) or (len(names) > 1 and sum(1 for n in names if n) < 2):
        return None
    while len(names) > 1 and not names[-1]:
        names.pop()
    seen, out = {}, []
    for i, name in enumerate(names):
        name = name or f'Column {i + 1}'
        key = name.casefold()
        seen[key] = seen.get(key, 0) + 1
        out.append(name if seen[key] == 1 else f'{name} ({seen[key]})')
    return out


def _text(data):
    # BOM-marked UTF-16 is common in Windows estimating exports. Spreadsheet "Save as CSV" on Windows writes the
    # ANSI codepage (Windows-1252, a superset of Latin-1), which is not valid UTF-8 as soon as a name has an accent, a
    # degree sign or a currency symbol: when strict UTF-8 fails the bytes are read as Windows-1252 (every byte maps to
    # a character, so nothing is dropped) and the caller says so (see legacy_encoded).
    if data.startswith((b'\xff\xfe', b'\xfe\xff')):
        return data.decode('utf-16')
    try:
        return data.decode('utf-8-sig')
    except UnicodeDecodeError:
        try:
            return data.decode('cp1252')
        except UnicodeDecodeError:  # the five bytes Windows-1252 leaves undefined: Latin-1 maps them to controls
            return data.decode('latin-1')


def legacy_encoded(data):
    """True when the text is not UTF-8/UTF-16 and was read as Windows-1252 (Latin-1), so the review can say so."""
    if data.startswith((b'\xff\xfe', b'\xfe\xff')):
        return False
    try:
        data.decode('utf-8-sig')
        return False
    except UnicodeDecodeError:
        return True


_LEGACY_NOTE = ('The file is not UTF-8; it was read as Windows-1252 (Latin-1). Check that accented names and symbols '
                'look right below.')


def _delimited(data, suffix, header_row, max_rows):
    try:
        text = _text(data)
        delimiter = '\t' if suffix == '.tsv' else None
        if delimiter is None:
            # Detect against the header, not preamble text or irregular data rows.
            header = text.splitlines()[header_row - 1]
            try:
                delimiter = csv.Sniffer().sniff(header, delimiters=',;\t|').delimiter
            except csv.Error:
                delimiter = ','
        reader = csv.reader(io.StringIO(text), delimiter=delimiter, strict=True)
        for _ in range(header_row - 1):
            next(reader)
        headers = next(reader)
        rows = []
        for cells in reader:
            if not any(str(v).strip() for v in cells):
                continue
            if len(rows) >= max_rows:
                raise lib.LibraryError(422, 'imports are limited to 20000 rows')
            # Physical line numbers survive blank lines, preambles and quoted cells.
            rows.append((reader.line_num, cells))
        return Table(headers, rows, header_row=header_row, warnings=[_LEGACY_NOTE] if legacy_encoded(data) else [])
    except (UnicodeError, StopIteration, IndexError, csv.Error):
        raise lib.LibraryError(422, 'use UTF-8 or BOM-marked UTF-16 delimited text with a header row')


def _json(data, kind, max_rows):
    try:
        def reject_constant(value):
            raise ValueError('non-finite number')
        def unique_object(pairs):
            result = {}
            for key, value in pairs:
                if key in result:
                    raise ValueError(f'duplicate field: {key}')
                result[key] = value
            return result
        packet = json.loads(_text(data), parse_constant=reject_constant, object_pairs_hook=unique_object)
        if isinstance(packet, dict):
            if packet.get('kind', kind) != kind:
                raise ValueError('file kind does not match the selected library section')
            packet = packet.get('rows')
        if not isinstance(packet, list) or not packet or any(not isinstance(row, dict) for row in packet):
            raise ValueError('use an array of records or an object with kind and rows')
        if len(packet) > max_rows:
            raise ValueError('imports are limited to 20000 rows')
        headers = list(dict.fromkeys(key for row in packet for key in row))
        return Table(headers, [(n, [row.get(key, MISSING) for key in headers]) for n, row in enumerate(packet, 1)])
    except (UnicodeError, ValueError, RecursionError):
        raise lib.LibraryError(422, 'invalid JSON library: use finite values, unique fields and an array of records (or kind and rows)')


def _xlsx(data, filename, sheet, header_row, max_rows):
    """One worksheet's values. A formula imports the value the workbook saved with it (what the person sees in Excel);
    a formula Excel never calculated has none, so its row is left out and listed for the review, never read as a blank
    price. A date or an error cell is text: it fails only a price it is mapped to, never the whole file."""
    import datetime as dt
    import openpyxl
    from openpyxl.styles.numbers import is_date_format
    try:
        lib.validate_xlsx(data, filename)
    except lib.LibraryError as exc:
        raise lib.LibraryError(422, exc.message) from exc
    workbook = openpyxl.load_workbook(io.BytesIO(data), read_only=True, data_only=False, keep_links=False)
    saved = openpyxl.load_workbook(io.BytesIO(data), read_only=True, data_only=True, keep_links=False)
    try:
        if sheet and sheet not in workbook.sheetnames:
            raise lib.LibraryError(422, 'choose an existing worksheet')
        selected = workbook[sheet] if sheet else workbook.active
        if selected is None:
            raise lib.LibraryError(422, 'choose a worksheet')
        values = saved[selected.title]
        # Restrict dimensions before iteration, including maliciously inflated ranges.
        if selected.max_column and selected.max_column > 100:
            raise lib.LibraryError(422, 'imports are limited to 100 columns; remove unused formatted columns')
        if selected.max_row and selected.max_row > max_rows + header_row:
            raise lib.LibraryError(422, 'imports are limited to 20000 rows; remove unused formatted rows')
        iterator = zip(selected.iter_rows(min_row=header_row), values.iter_rows(min_row=header_row))
        cells, _ = next(iterator)
        if any(cell.data_type in ('f', 'e') for cell in cells):
            raise lib.LibraryError(422, 'header cells must contain names, not formulas or errors')
        result = Table([cell.value for cell in cells], [], sheets=workbook.sheetnames,
                       sheet=selected.title, header_row=header_row, source_format='xlsx')
        formula_rows = []
        for n, (cells, shown) in enumerate(iterator, header_row + 1):
            row = []
            uncalculated = False
            for column, (cell, value_cell) in enumerate(zip(cells, shown)):
                value = cell.value
                if cell.data_type == 'f':
                    value = value_cell.value
                    if value is None:
                        uncalculated = True
                    else:
                        formula_rows.append(n)
                if cell.data_type == 'e' or (isinstance(value, str) and value.strip().upper() in CELL_ERRORS):
                    value = str(value)
                    result.text_cells[n, column] = value
                elif isinstance(value, (dt.datetime, dt.date, dt.time)) or (
                        is_date_format(cell.number_format) and isinstance(value, (int, float)) and not isinstance(value, bool)):
                    text = value.isoformat() if isinstance(value, (dt.datetime, dt.date, dt.time)) else str(value)
                    result.text_cells[n, column] = text[:10] if isinstance(value, dt.datetime) and not value.time() else text
                    value = result.text_cells[n, column]
                row.append(value)
            if not any(v is not None for v in row) and not uncalculated:
                continue
            if len(result.rows) >= max_rows:
                raise lib.LibraryError(422, 'imports are limited to 20000 rows')
            if uncalculated:
                result.row_flags[n] = {'left_out': 'a formula here has no saved value (open the file in Excel, save '
                                                    'it, and import it again)', 'text': _row_text(row)}
                continue
            for column, cell in enumerate(cells):
                value = row[column]
                # Ignore literal percent symbols quoted/escaped in the format.
                fmt = re.sub(r'"[^"]*"|\\.', '', cell.number_format or '')
                if '%' in fmt and isinstance(value, (int, float)) and not isinstance(value, bool):
                    result.percent_cells.add((n, column))
                if re.fullmatch(r'0{2,}', fmt) and isinstance(value, (int, float)) and not isinstance(value, bool) and value >= 0 and float(value).is_integer():
                    result.text_cells[n, column] = str(int(value)).zfill(len(fmt))
            result.rows.append((n, row))
        if formula_rows:
            rows = sorted(set(formula_rows))
            shown = ', '.join(str(r) for r in rows[:10]) + ('…' if len(rows) > 10 else '')
            result.warnings.append(f'Values in formula cells are the ones the workbook saved (rows {shown}).')
        return result
    except StopIteration:
        raise lib.LibraryError(422, 'workbook needs a header row')
    finally:
        workbook.close()
        saved.close()


def _row_text(cells):
    return ' · '.join(str(v).strip() for v in cells if v not in (None, '', MISSING) and str(v).strip())[:160]


def _kind_score(kind, rows):
    """For a labor, crew or other non-item import: the most columns one of the top rows names of that kind's fields. A
    workbook with a price sheet and a labor sheet opened its labor import on the price sheet, nothing mappable (drywall
    trade check 2026-11-21). 0 for an item import, which keeps choosing by the price-list words alone."""
    if not kind or kind == 'items':
        return 0
    import costbook
    norm = lambda v: re.sub(r'[^a-z0-9]', '', str(v).lower())   # noqa: E731 (costbook.preview's header matching)
    names = set()
    for field in costbook.IMPORT_FIELDS.get(kind, ()):
        names |= {norm(field), *(norm(a) for a in costbook.ALIASES.get(field, ()))}
    if kind == 'labor_classes':
        names |= {'craft', 'classification', 'trade', 'position', 'crew', 'crewname', 'worker', 'laborclass'}
    return max((sum(1 for v in values or () if isinstance(v, str) and norm(v) in names) for values in list(rows)[:20]),
               default=0)


def options(data, filename, *, max_bytes, sheet=None, kind='items'):
    """Discover worksheets without requiring the cover sheet to be a rate table: the sheet offered first is the one that
    reads most like a price or rate table (a workbook often opens on a cover or terms sheet), with its header row; for a
    labor or other non-item import, first the sheet whose columns name that kind's fields.
    With `sheet` (the person picked another worksheet), that sheet's own header row."""
    if len(data) > max_bytes:
        raise lib.LibraryError(422, 'imports are limited to 10 MB')
    suffix = Path(filename).suffix.lower()
    if suffix in ('.ods', '.xlsm', '.xls', '.xlsb'):
        import legacy_spreadsheets
        found = legacy_spreadsheets.read(data, filename, inspect_only=True)
        best, row = found.get('sheet'), 1
        scored = []
        for name in found.get('sheets') or []:
            if sheet and name != sheet:
                continue
            head, first = None, 1
            # A merged title band or group header above the real header is fine for the import (the reader refuses
            # merged cells only at or below the header row), but a scan that starts at row 1 trips over it and would
            # skip the sheet; start the scan below the merged rows instead.
            for first in range(1, 11):
                try:
                    head = legacy_spreadsheets.read(data, filename, sheet=name, header_row=first, max_rows=20000)
                    break
                except lib.LibraryError as exc:
                    if 'Unmerge cells' not in exc.message:
                        break
            if head is None:
                continue
            by_row = {first: head['headers'], **{r: cells for r, cells in head['rows'] if r <= 20}}
            rows = [by_row.get(r, []) for r in range(1, 21)]
            scored.append(((_kind_score(kind, rows), header_score_of(rows)), name, header_row_values(rows)))
        if sheet and scored:
            return {**found, 'sheet': sheet, 'header_row': scored[0][2]}
        if scored and max(scored)[0] > (0, 0):
            _, best, row = max(scored, key=lambda t: (t[0], -found['sheets'].index(t[1])))
        return {**found, 'sheet': best, 'header_row': row}
    if suffix == '.txt' and not _is_delimited(data, 1):
        return {'sheets': [], 'sheet': '', 'header_row': 1, 'source': 'text'}
    if suffix == '.pdf' or suffix in IMAGE_SUFFIXES:
        read = document_read(data, suffix)
        sheets = document_sheets(read)
        if not sheets:
            raise lib.LibraryError(422, 'No prices were found in this document.' if not read.get('ocr_unavailable') else
                                        SCAN_UNREAD)
        best = sheet if sheet in [n for n, _, _ in sheets] else max(sheets, key=_priced_rows)[0]
        return {'sheets': [n for n, _, _ in sheets], 'sheet': best, 'header_row': 1,
                'source': 'image' if suffix in IMAGE_SUFFIXES else 'pdf'}
    if suffix in ('.csv', '.tsv', '.txt'):
        # a delimited price list can open with a title or notes too (the wizard's "detect the header row")
        try:
            lines = _text(data).splitlines()[:40]
        except UnicodeError:
            raise lib.LibraryError(422, 'use UTF-8 or BOM-marked UTF-16 delimited text with a header row')
        rows = []
        for line in lines[:20]:
            try:
                delimiter = '\t' if suffix == '.tsv' else csv.Sniffer().sniff(line, delimiters=',;\t|').delimiter
            except csv.Error:
                delimiter = ','
            try:
                rows.append(next(csv.reader([line], delimiter=delimiter)) if line.strip() else [])
            except (csv.Error, StopIteration):
                rows.append([])
        return {'sheets': [], 'sheet': '', 'header_row': header_row_values(rows)}
    if suffix == '.json':
        return {'sheets': [], 'sheet': '', 'header_row': 1}
    import openpyxl
    try:
        lib.validate_xlsx(data, filename)
    except lib.LibraryError as exc:
        raise lib.LibraryError(422, exc.message) from exc
    workbook = openpyxl.load_workbook(io.BytesIO(data), read_only=True, data_only=True, keep_links=False)
    try:
        active = workbook.active or workbook[workbook.sheetnames[0]]
        if sheet:
            if sheet not in workbook.sheetnames:
                raise lib.LibraryError(422, 'choose an existing worksheet')
            return {'sheets': workbook.sheetnames, 'sheet': sheet,
                    'header_row': header_row_values(workbook[sheet].iter_rows(max_row=20, values_only=True))}
        scored = []
        for index, name in enumerate(workbook.sheetnames):
            rows = list(workbook[name].iter_rows(max_row=20, values_only=True))
            scored.append((_kind_score(kind, rows), header_score_of(rows), name == active.title, -index, name,
                           header_row_values(rows)))
        fit, score, _, _, name, row = max(scored)
        if fit <= 0 and score <= 0:
            return {'sheets': workbook.sheetnames, 'sheet': active.title, 'header_row': _header_row(active)}
        return {'sheets': workbook.sheetnames, 'sheet': name, 'header_row': row}
    finally:
        workbook.close()


def _header_row(worksheet, scan=20):
    """The row that names the columns: the first of the top rows with two or more cells, all of them distinct text.
    A price sheet often opens with a title or notes above it (trade check 2026-10-30); 1 when no row looks like one."""
    return header_row_values(worksheet.iter_rows(max_row=scan, values_only=True))


# The words a price list, labor sheet or rate table heads its columns with. A row naming several of them is the header,
# even under a title band or a merged group header ("Product | Pricing" above "Item # | Description | U/M | Price").
_VOCAB = re.compile(r'^(item(no|number|code|desc(ription)?)?|code|sku|partno|partnumber|catalogno|description|desc|product'
                    r'(name|description|code|no)?|material|name|unit(price|cost|s)?|uom|um|unitofmeasure|per|price|'
                    r'netprice|listprice|cost|unitcost|each|rate|rateperhour|ratehr|hourlyrate|wage|basewage|burden|'
                    r'fringe|fringehr|craft|trade|labor(class|rate|cost|unit|perunit|hours)?|crew|dayrate|crewday|'
                    r'hoursday|hoursperday|task|vendor|supplier|manufacturer|category|type|waste|coverage|qty|quantity|'
                    r'costcode|csi|division|equipment|period|tax(rate)?|notes?|section|size|color|finish|mfr|brand|'
                    r'style|model|ext(ended)?|amount|total|'
                    # supplier shorthand: "DESCR | PKG | UM | NET $", "ORD | SHP", "List Price | Contract Price", "Unit Rate"
                    r'descr|pkg(qty)?|pack(qty|size)?|package|net|netcost|neteach|contract(price)?|your(price|cost)|'
                    r'unitrate|mult(iplier)?|ord(ered)?|shp|shipped|scope|selluom|sellunit|'
                    # the same headers in Spanish, French and Portuguese (accents folded): "Código | Descripción |
                    # Unidad | Precio", "Référence | Désignation | Unité | Prix", "Código | Descrição | Unidade | Preço"
                    r'codigo|clave|referencia|reference|ref|descripcion|designation|libelle|descricao|producto|produit|'
                    r'produto|articulo|article|artigo|concepto|nombre|nom|nome|unidad|unidades|unite|unidade|'
                    r'precio(unitario)?|prix(unitaire)?|preco(unitario)?|costo(unitario)?|cout|custo|importe|montant|'
                    r'valor(unitario)?|cantidad|quantite|quantidade|proveedor|fournisseur|fornecedor|categoria|'
                    r'categorie|salario|sueldo|salaire|oficio|metier|cuadrilla|equipe)$')


def _vocab_norm(value):
    return re.sub(r'[^a-z]', '', fold(value).replace('#', 'no'))


def header_score_of(rows):
    """How strongly the top rows read as a table's header: the best row's count of known column words."""
    best = 0
    for values in list(rows)[:20]:
        best = max(best, _header_score(values))
    return best


def _header_score(values):
    named = [v for v in values or () if isinstance(v, str) and v.strip()]
    if len(named) < 2 or any(re.fullmatch(r'\s*\$?-?[\d,]+(\.\d+)?\s*%?\s*', v) for v in named):
        return 0
    return sum(1 for v in named if _VOCAB.match(_vocab_norm(v)) or any(_VOCAB.match(_vocab_norm(part))
               for part in re.split(r'[\s/()$]+', v) if part))


def header_row_values(rows):
    rows = [list(values or ()) for values in list(rows)[:20]]
    scores = [_header_score(values) for values in rows]
    if scores and max(scores) >= 2:
        return scores.index(max(scores)) + 1
    return _header_row_values(rows)


# ── price lists that are not tables: pasted text, typed / scanned PDFs, photos of a quote ─────────────────────────────
# One reading for all of them: printed lines become rows of a small table (Code, Description, Unit, Price), with every
# line that holds no price kept as a row of its own, so the review lists it as left out instead of losing it. A line
# with two prices, or a word OCR read uncertainly, is flagged for the person: nothing is chosen for them silently.
# (?<![A-Za-z0-9]-): a number glued to a hyphenated identifier is part of it ("Q-1042", "555-0100"), not a price
MONEY = re.compile(r'(?<![\w.])(?<![A-Za-z0-9]-)(?:\$\s?)?(?:\d{1,3}(?:,\d{3})+|\d+)(?:\.\d{1,4})?(?![\w%])|(?<![\w.])\$\s?\.\d{1,4}\b')
UNIT_WORDS = {'sf', 'sqft', 'sy', 'sqyd', 'lf', 'ea', 'each', 'pc', 'pcs', 'gal', 'pail', 'bag', 'box', 'bx', 'roll',
              'rl', 'tube', 'carton', 'ctn', 'sheet', 'sht', 'cy', 'cf', 'case', 'cs', 'kit', 'can', 'pallet', 'hr', 'hour',
              'day', 'week', 'wk', 'month', 'mo', 'ls', 'lot', 'set', 'pair', 'bucket', 'drum', 'lb', 'ton', 'sq', 'ft',
              'yd', 'm', 'm2', 'qt'}
_CODE = re.compile(r'^(?=[A-Z0-9#./-]*\d)(?=[A-Z0-9#./-]*[A-Z-])[A-Z0-9][A-Z0-9#./-]{2,24}$')
_LEADERS = re.compile(r'[\s.·•_:=>~-]+$')
DOC_HEADERS = ['Code', 'Description', 'Unit', 'Price']
_HEADER_WORDS = re.compile(r'^(item|items|item#|#|no\.?|code|sku|part|description|desc\.?|product|material|unit|units|u/?m|'
                           r'uom|price|cost|net|amount|rate|qty|quantity|each|ext\.?|extended|total|per|labor|wage|'
                           r'hourly|craft|task|crew|day|'
                           # a labor or crew sheet's own columns ("Labor class  Base wage  Burden %  Fringe", "Crew
                           # Labor class  Count"): kept as its columns, so the wage is not read as a price line
                           r'class|classification|base|burden|fringes?|benefits?|%|journeyman|apprentice|count|members?|'
                           r'headcount|name|trade|pay|\$/hr|hr|hours|'
                           r'codigo|descripcion|unidad|precio|cantidad|designation|unite|prix|descricao|unidade|preco)$',
                           re.I)


def _money_value(text):
    raw = text.replace('$', '').replace(',', '').strip()
    try:
        return float(raw)
    except ValueError:
        return None


def _is_delimited(data, header_row):
    """A .txt is a delimited export (tabs, pipes, commas) when its lines keep one column count; a pasted quote or email
    is prose with prices in it, read line by line instead."""
    try:
        lines = [ln for ln in _text(data).splitlines()[max(0, header_row - 1):] if ln.strip()][:60]
    except UnicodeError:
        return True   # the delimited reader reports the encoding
    if len(lines) < 2:
        return True
    for delimiter in ('\t', '|', ';', ','):
        counts = [next(csv.reader([ln], delimiter=delimiter), []).__len__() for ln in lines]
        if counts[0] >= 2 and sum(1 for c in counts if c == counts[0]) >= 0.8 * len(counts):
            return True
    return False


def price_line(text):
    """(code, description, unit, price text, note) of one printed line, or None when it states no price. A line with
    two different amounts keeps the last one and says so in the note (the review asks which is right)."""
    text = ' '.join(str(text or '').split())
    found = [m for m in MONEY.finditer(text) if _money_value(m.group()) is not None]
    # a size or count inside a description ("12x24", "50 lb", "200 SF roll", "30 days") is no price: a price either
    # carries a $ or cents, or stands at the end of the line
    priced = [m for m in found if '$' in m.group() or re.search(r'\.\d{2}\b', m.group())
              or (m.end() == len(text) and m is found[-1])]
    if not priced:
        return None
    unit_after = lambda m: _unit_after(text[m.end():])   # noqa: E731
    pick = priced[-1]
    # "$1,460.00 ea roll" / "$4.85/sf": the unit written right after the price
    unit = unit_after(pick)
    amounts = sorted({_money_value(m.group()) for m in priced})
    note = ''
    if len(amounts) > 1:
        note = 'this line states more than one price: ' + ', '.join(m.group().strip() for m in priced)
    head = text[:priced[0].start()]
    words = head.split()
    code = ''
    if words and _CODE.match(words[0].upper()) and words[0] == words[0].upper():
        code, words = words[0], words[1:]
    description = _LEADERS.sub('', ' '.join(words)).strip(' -–—:')
    if not unit:
        # "Porcelain tile, SF  4.85": a unit word printed just before the price
        tail = description.split()
        if tail and tail[-1].lower().strip('.,') in UNIT_WORDS and len(tail) > 1:
            unit = tail[-1].strip('.,')
            description = ' '.join(tail[:-1]).rstrip(' ,-')
    return code, description, unit, pick.group().strip(), note


def _unit_after(rest):
    """The unit printed after a price: "/sf", "per SF", "/ bag", "ea roll" (each roll), "SY"."""
    words = re.findall(r'[A-Za-z][A-Za-z0-9.]*', rest[:30])
    picked = ''
    for word in words[:3]:
        token = word.lower().strip('.')
        if token in ('per', 'a', 'an', 'the'):
            continue
        if token in UNIT_WORDS:
            picked = word.strip('.')
            if token not in ('ea', 'each'):
                return picked   # "ea roll": the roll is the unit
            continue
        break
    return picked


# A unit printed in a description when the list has no Unit column: "Carpet tile 24x24 (SF)", "Broadloom, per SY",
# "Grout /BAG", "Moisture barrier roll 100 SF (RL)", "Self-leveler 50lb BAG". Only at the end of the text; a bare word
# only when it is written in capitals and not right after a number ("roll 100 SF" is a size, not the unit).
_UNIT_PAREN = re.compile(r'\(\s*([A-Za-z][A-Za-z0-9]{0,5})\.?\s*\)\s*$')
_UNIT_PER = re.compile(r'(?:\bper\s+|/\s*)([A-Za-z][A-Za-z0-9]{0,5})\.?\s*\)?\s*$', re.I)
_UNIT_BARE = re.compile(r'(?<![\d.])[\s,;–—-]+([A-Z][A-Z0-9]{1,4})\.?\s*$')
_UNIT_BARE_NOT = {'set', 'can', 'lot', 'pair', 'ft', 'sq', 'yd', 'day', 'week', 'wk', 'month', 'mo', 'hr', 'hour', 'm', 'qt'}


def unit_in_text(text):
    """The unit a description ends with ("(SF)", "per SY", "/bag", " RL"), normalized, or '' when it names none."""
    from modules.estimator_guide.engines.takeoff import norm_unit
    text = str(text or '').strip()
    if not text:
        return ''
    for pattern, refuse in ((_UNIT_PAREN, ()), (_UNIT_PER, ()), (_UNIT_BARE, _UNIT_BARE_NOT)):
        m = pattern.search(text)
        if m and m.group(1).lower() in UNIT_WORDS and m.group(1).lower() not in refuse and m.start() > 0:
            word = m.group(1).lower()
            return 'ea' if word == 'each' else norm_unit(word)
    return ''


def _pasted(data, max_rows):
    try:
        text = _text(data)
    except UnicodeError:
        raise lib.LibraryError(422, 'use UTF-8 or BOM-marked UTF-16 text')
    table = Table(list(DOC_HEADERS), [], source_format='text')
    for n, line in enumerate(text.splitlines(), 1):
        if not line.strip():
            continue
        if len(table.rows) >= max_rows:
            raise lib.LibraryError(422, 'imports are limited to 20000 rows')
        _add_line(table, n, line)
    if not any(row[3] for _, row in table.rows):
        raise lib.LibraryError(422, 'no line of this text states a price; paste the price list itself (one item per '
                                    'line with its price), or upload the spreadsheet')
    table.warnings.append('Read line by line from pasted text: check each description, unit and price.')
    return table


def _add_line(table, n, line, uncertain=''):
    parsed = price_line(line)
    if parsed is None:
        table.rows.append((n, ['', ' '.join(line.split()), '', '']))
        return
    code, description, unit, price, note = parsed
    table.rows.append((n, [code, description, unit, price]))
    if note:
        table.row_flags[n] = {'ambiguous_price': note, 'text': ' '.join(line.split())[:160]}
    elif uncertain:
        table.row_flags[n] = {'uncertain': uncertain, 'text': ' '.join(line.split())[:160]}


# ── documents ────────────────────────────────────────────────────────────────────────────────────────────────────────
DOC_MAX_PAGES = 60
OCR_CONFIDENT = 0.9


def estimating_read_options(run_json):
    """A price list, labor sheet or quote is the company's own cost document: free to read on every plan. A reader that
    gates plan-sheet content (a run_json with plan_content) is told this is not plan content."""
    import inspect
    try:
        accepts = 'plan_content' in inspect.signature(run_json).parameters
    except (TypeError, ValueError):
        accepts = False
    return {'plan_content': False} if accepts else {}


HEIC_BRANDS = (b'heic', b'heix', b'hevc', b'hevx', b'mif1', b'msf1', b'heim', b'heis')
HEIC_TIMEOUT_S = 30
SEND_AS_JPEG = ('This computer has no HEIC decoder, so the photo can\'t be read. Send it as a JPEG instead: on the '
                'iPhone, Settings › Camera › Formats › Most Compatible (new photos), or Share › Save as JPEG (this one).')
# Windows decodes HEIC only with the HEIF / HEVC Video Extensions installed; WIC (System.Windows.Media.Imaging) uses them
_WIC_TO_JPEG = """param($source, $target)
$ErrorActionPreference = 'Stop'
Add-Type -AssemblyName PresentationCore
$decoder = [System.Windows.Media.Imaging.BitmapDecoder]::Create([Uri]$source, 'PreservePixelFormat', 'OnLoad')
$encoder = New-Object System.Windows.Media.Imaging.JpegBitmapEncoder
$encoder.QualityLevel = 92
$encoder.Frames.Add($decoder.Frames[0])
$stream = [System.IO.File]::Create($target)
try { $encoder.Save($stream) } finally { $stream.Close() }
"""


def heic_check(data):
    """An iPhone photo (HEIC/HEIF) by its container brand; a file that is not one is refused as such."""
    if data[4:8] != b'ftyp' or data[8:12] not in HEIC_BRANDS:
        raise lib.LibraryError(422, "That file isn't a HEIC photo.")


def heic_to_jpeg(data):
    """HEIC → JPEG with the operating system's own decoder, never one bundled here (no HEVC code ships with the app):
    macOS `sips`; Windows WIC through PowerShell when the HEIF/HEVC extensions are installed; elsewhere, or when the
    decoder fails, the plain "send it as a JPEG" answer. An argument list (no shell), a deadline, temp files removed."""
    import shutil
    import subprocess
    import sys
    import tempfile
    heic_check(data)
    if sys.platform == 'darwin':
        tool = shutil.which('sips') or ('/usr/bin/sips' if Path('/usr/bin/sips').exists() else None)
        command = (lambda src, out: [tool, '-s', 'format', 'jpeg', str(src), '--out', str(out)]) if tool else None
    elif sys.platform == 'win32':
        tool = shutil.which('powershell') or shutil.which('powershell.exe')
        command = (lambda src, out: [tool, '-NoProfile', '-NonInteractive', '-ExecutionPolicy', 'Bypass', '-File',
                                     str(Path(src).with_name('to_jpeg.ps1')), str(src), str(out)]) if tool else None
    else:
        command = None
    if command is None:
        raise lib.LibraryError(422, SEND_AS_JPEG)
    with tempfile.TemporaryDirectory(prefix='otp-heic-') as folder:
        src, out = Path(folder) / 'photo.heic', Path(folder) / 'photo.jpg'
        src.write_bytes(data)
        if sys.platform == 'win32':
            (Path(folder) / 'to_jpeg.ps1').write_text(_WIC_TO_JPEG, encoding='utf-8')
        try:
            done = subprocess.run(command(src, out), stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                                  timeout=HEIC_TIMEOUT_S, shell=False)
        except (OSError, subprocess.TimeoutExpired):
            raise lib.LibraryError(422, SEND_AS_JPEG) from None
        if done.returncode != 0 or not out.is_file() or not out.stat().st_size:
            raise lib.LibraryError(422, SEND_AS_JPEG)
        return out.read_bytes()


HOSTED_RETRY_S = 120.0
_HOSTED_DOWN: dict[str, float] = {}


def document_read(data, suffix):
    """The read of a price-list document, cached by content (the wizard reads a file more than once: options, columns,
    every re-check). A digital PDF is read here from its text layer (price_documents.py, a bounded process). A scan or
    a photo goes to Kentucky AI's free hosted price-list reader (price_list_reader.py), which reads it exactly as this
    app read it before the Plan Indexer's readers left it; when that cannot answer (signed out, offline, today's limit)
    it is read on this computer by the open-source OCR (os_ocr.py) and marked ``offline``: accuracy may be lower, and
    the next read tries Kentucky AI again."""
    import hashlib
    import tempfile
    digest = hashlib.sha256(data).hexdigest()
    if suffix in HEIC_SUFFIXES:
        # checked and converted before the cache: a HEIC is never read without the OS decoder
        heic_check(data)
    folder_cache = lib.root() / 'costbook_imports' / 'documents'
    cache = folder_cache / f'{digest}.json'
    try:
        return json.loads(cache.read_text())
    except (OSError, ValueError):
        pass
    if suffix == '.pdf' and not data.startswith(b'%PDF'):
        raise lib.LibraryError(422, "That file isn't a PDF.")
    if suffix in HEIC_SUFFIXES:
        data, suffix = heic_to_jpeg(data), '.jpg'
    offline = folder_cache / f'{digest}.offline.json'
    if time.monotonic() - _HOSTED_DOWN.get(digest, -1e9) < HOSTED_RETRY_S and offline.is_file():
        # the wizard reads a file several times in a minute: the reader that just failed is not asked again each time
        return {**json.loads(offline.read_text()), 'offline': True}
    local = _price_document(data, suffix, 'text')
    if local.get('needs_ocr'):
        import price_list_reader
        try:
            read = price_list_reader.read(data, suffix, DOC_MAX_PAGES)
            _HOSTED_DOWN.pop(digest, None)
        except price_list_reader.Unreachable as why:
            _HOSTED_DOWN[digest] = time.monotonic()
            try:
                read = json.loads(offline.read_text())
            except (OSError, ValueError):
                read = _price_document(data, suffix, 'os-ocr')
                if not read.get('ocr_unavailable'):
                    offline.parent.mkdir(parents=True, exist_ok=True)
                    lib._write_json(offline, read)
            return {**read, 'offline': True, 'offline_why': str(why)}
    else:
        read = local
    cache.parent.mkdir(parents=True, exist_ok=True)
    lib._write_json(cache, read)
    return read


def _price_document(data, suffix, mode):
    """price_documents.py on one document: mode "text" (the text layer) in a bounded process; "os-ocr" (offline) here,
    since the open-source OCR runs in its own Node process (os_ocr.py, its own time limit) that a memory-capped reading
    sidecar cannot start."""
    import tempfile
    from reading.launch import ReadingSidecarError, run_json
    from reading.settings import SETTINGS
    with tempfile.TemporaryDirectory(prefix='otp-pricedoc-') as folder:
        source = Path(folder) / ('source' + suffix)
        source.write_bytes(data)
        if mode == 'os-ocr':
            import price_documents
            try:
                return price_documents.read(str(source), DOC_MAX_PAGES, 'os-ocr')
            except Exception:  # noqa: BLE001 - a broken file reads as unreadable, as the bounded reader says it
                raise lib.LibraryError(422, "This document couldn't be read. Ask the vendor for the spreadsheet, or type "
                                            'the prices in the Library.') from None
        try:
            return run_json('price-documents', 'backend.price_documents', (str(source), str(DOC_MAX_PAGES), mode),
                            timeout_s=SETTINGS.timeouts['grid'] * 6, **estimating_read_options(run_json))
        except ReadingSidecarError:
            raise lib.LibraryError(422, "This document couldn't be read. Ask the vendor for the spreadsheet, or type the "
                                        'prices in the Library.') from None


def document_sheets(read):
    """[(name, kind, payload)] of one read document: each ruled table, then the pages read as printed lines."""
    out = []
    for k, table in enumerate(read.get('tables') or [], 1):
        out.append((f"PDF table {k} (page {table['page']})", 'table', table))
    lines = read.get('lines') or []
    if lines:
        ocr = any(line.get('ocr') for line in lines)
        pages = sorted({line['page'] for line in lines})
        where = f"page {pages[0]}" if len(pages) == 1 else f"pages {pages[0]}–{pages[-1]}"
        out.append((f"Scanned text, {where} (OCR)" if ocr else f"Text, {where}", 'lines', lines))
    return out


def _document(data, suffix, sheet, max_rows):
    read = document_read(data, suffix)
    sheets = document_sheets(read)
    if not sheets:
        if read.get('ocr_unavailable'):
            raise lib.LibraryError(422, SCAN_UNREAD)
        raise lib.LibraryError(422, 'No prices were found in this document.')
    names = [name for name, _, _ in sheets]
    if sheet and sheet not in names:
        raise lib.LibraryError(422, 'choose an existing table')
    name, kind, payload = next(s for s in sheets if s[0] == sheet) if sheet else max(
        sheets, key=lambda s: _priced_rows(s))
    table = (_ruled_table(payload) if kind == 'table' else _lines_table(payload))
    table.sheets, table.sheet, table.source_format = names, name, 'pdf' if suffix == '.pdf' else 'image'
    if len(table.rows) > max_rows:
        raise lib.LibraryError(422, 'imports are limited to 20000 rows')
    if read.get('offline'):
        table.warnings.append(OFFLINE_NOTE)
    if any(line.get('ocr') for line in (payload if kind == 'lines' else [])):
        table.warnings.append('Read from a scan or photo by text recognition: check every price and unit against '
                              'the original before importing.')
    elif kind == 'table':
        table.warnings.append('Read from the PDF table as printed: check the preview before importing.')
    else:
        table.warnings.append('Read from the PDF text line by line: check each description, unit and price.')
    return table


SCAN_UNREAD = ("This is a scan, and it couldn't be read: Kentucky AI's price-list reader could not be reached and text "
               'recognition could not run on this computer. Try again when online, or ask for the spreadsheet.')
OFFLINE_NOTE = ('Read offline on this computer (Kentucky AI\'s price-list reader could not be reached): accuracy may be '
                'lower. Sign in, or try again when online, for the full reading.')


def _priced_rows(sheet):
    _, kind, payload = sheet
    if kind == 'table':
        return sum(1 for row in payload['rows'][1:] if any(MONEY.search(c or '') for c in row))
    return sum(1 for line in payload if price_line(' '.join(w['text'] for w in line['words'])))


def _ruled_table(found):
    rows = [[' '.join(str(c or '').split()) for c in r] for r in found.get('rows') or []]
    rows = [r for r in rows if any(r)]
    if len(rows) >= 2 and sum(1 for c in rows[0] if c) == 1 and len(rows[0]) > 1:
        rows = rows[1:]   # a title band spanning the table is not its header
    if not rows:
        raise lib.LibraryError(422, 'that table is empty')
    header = header_row_values(rows[:20])
    return Table(rows[header - 1], [(n, r) for n, r in enumerate(rows[header:], header + 1)], header_row=header)


_OCR_DIGIT = (re.compile(r'(?<=\d)[oO](?=\d|\b)|(?<=\d\d)[oO]|(?<=\d)[oO](?=[oO]?\d)'),
              re.compile(r'(?<=\d)[lI|](?=\d)'))


def ocr_fix(text):
    """The glyph confusions text recognition makes inside numbers and the units after them ("2o0" for 200, "1I5" for 115,
    "50 Ib" for 50 lb). Only between digits, or "Ib" after a number: words are never respelled."""
    text = _OCR_DIGIT[0].sub('0', text)
    text = _OCR_DIGIT[1].sub('1', text)
    return re.sub(r'(?<=\d)(\s?)Ib\b', r'\1lb', text)


def _lines_table(lines):
    """Printed lines → rows. Under a header line ("Item  Description  Unit  Price") each word goes to the column it sits
    under; without one, each line is read as a price line (code, description, price, unit)."""
    for line in lines:
        if line.get('ocr'):
            # one pass over each OCR word, and over neighbours ("50" "Ib") through the joined text below
            for word in line['words']:
                word['text'] = ocr_fix(word['text'])
            joined = ocr_fix(' '.join(w['text'] for w in line['words'])).split(' ')
            if len(joined) == len(line['words']):
                for word, text in zip(line['words'], joined):
                    word['text'] = text
    texts = [' '.join(w['text'] for w in line['words']) for line in lines]
    head = next((i for i, line in enumerate(lines[:40]) if _header_line(line['words'])), None)
    table = Table(list(DOC_HEADERS), [])
    if head is None:
        for n, (line, text) in enumerate(zip(lines, texts), 1):
            low = [w for w in line['words'] if w.get('conf', 1) < OCR_CONFIDENT]
            _add_line(table, n, text, _uncertain(low))
        return table
    columns = _columns(lines[head]['words'])
    table.headers = [c['name'] for c in columns]
    table.header_row = head + 1
    for n, line in enumerate(lines[head + 1:], head + 2):
        cells = [''] * len(columns)
        low = []
        for word in line['words']:
            centre = (word['x0'] + word['x1']) / 2
            index = next((i for i, c in enumerate(columns) if centre < c['right']), len(columns) - 1)
            cells[index] = (cells[index] + ' ' + word['text']).strip()
            if word.get('conf', 1) < OCR_CONFIDENT:
                low.append(word)
        table.rows.append((n, _mend_price_cells(table.headers, cells)))
        text = texts[n - 1]
        amounts = [m.group() for m in MONEY.finditer(text) if '$' in m.group() or re.search(r'\.\d{2}\b', m.group())]
        # two amounts under two price columns ("List price", "Net price") are a question; a wage beside its fringe in
        # a labor sheet's own columns is not
        priced = [i for i, c in enumerate(cells) if MONEY.fullmatch(c.strip() or 'x') and _PRICE_HEADER.search(table.headers[i])]
        if len(set(amounts)) > 1 and len(priced) > 1:
            table.row_flags[n] = {'ambiguous_price': 'this line states more than one price: ' + ', '.join(amounts),
                                  'text': text[:160]}
        elif low:
            table.row_flags[n] = {'uncertain': _uncertain(low), 'text': text[:160]}
    return table


def _uncertain(words):
    if not words:
        return ''
    return 'text recognition was unsure of ' + ', '.join(f'“{w["text"]}”' for w in words[:4])


def _header_line(words):
    named = [w for w in words if _HEADER_WORDS.match(fold(w['text'].strip(':')))]
    return len(named) >= 2 and len(named) >= 0.6 * len(words) and not any(MONEY.fullmatch(w['text']) for w in words)


def _columns(words):
    """A header line's column names and each column's right edge (half way to the next name). Words of one name sit
    closer than a column gap ("Unit Price")."""
    groups = []
    for word in words:
        if groups:
            prev = groups[-1]
            height = max(1.0, word['y1'] - word['y0'])
            if word['x0'] - prev['x1'] < 0.9 * height:
                prev.update(name=prev['name'] + ' ' + word['text'], x1=word['x1'])
                continue
        groups.append({'name': word['text'], 'x0': word['x0'], 'x1': word['x1']})
    height = max(1.0, sum(w['y1'] - w['y0'] for w in words) / len(words))
    for i, group in enumerate(groups):
        # columns of text are left-aligned under their names: a word belongs to the column whose name starts at or
        # before it (a long description runs far past its short header)
        group['right'] = groups[i + 1]['x0'] - height if i + 1 < len(groups) else float('inf')
    return groups


_PRICE_HEADER = re.compile(r'price|cost|amount|rate|\$', re.I)


def _mend_price_cells(headers, cells):
    """A right-aligned price wider than its header starts left of it, under the column before: move a trailing amount
    there into the empty price column."""
    for index, name in enumerate(headers):
        if index == 0 or cells[index] or not _PRICE_HEADER.search(name):
            continue
        before = cells[index - 1].split()
        if before and MONEY.fullmatch(before[-1]) and ('$' in before[-1] or '.' in before[-1]):
            cells[index] = before[-1]
            cells[index - 1] = ' '.join(before[:-1])
    return cells


def _header_row_values(rows):
    for n, values in enumerate(rows, 1):
        named = [v for v in values if v is not None and str(v).strip()]
        # delimited text reads every cell as text: a header has no cell that parses as a number
        if any(isinstance(v, str) and re.fullmatch(r'\s*\$?-?[\d,]+(\.\d+)?\s*%?\s*', v) for v in named):
            continue
        if len(named) >= 2 and all(isinstance(v, str) for v in named) and len({v.strip().casefold() for v in named}) == len(named):
            return n
    return 1
