"""Bounded, disposable reader process. Never imported by the web application.

Calamine alone loses errors and formatting. Verify the source's cell semantics
first, then compare its values to the audited source. No formula/cache is trusted.
"""
from __future__ import annotations

import datetime
from decimal import Decimal
import io
import json
import math
from pathlib import Path
import re
try:
    import resource
except ImportError:  # Windows
    resource = None
import sys
import zipfile
import xml.etree.ElementTree as ET

VERSION = "0.8.3"
POLICY = "legacy-spreadsheet-v1"
MAX_COLUMNS = 100
MAX_SHEETS = 32
MAX_CELLS = 500_000
MAX_EXPANDED = 64 * 1024 * 1024
ERRORS = {"#VALUE!", "#REF!", "#DIV/0!", "#NAME?", "#N/A", "#NUM!", "#NULL!"}
NS = {"table": "urn:oasis:names:tc:opendocument:xmlns:table:1.0",
      "office": "urn:oasis:names:tc:opendocument:xmlns:office:1.0",
      "text": "urn:oasis:names:tc:opendocument:xmlns:text:1.0",
      "style": "urn:oasis:names:tc:opendocument:xmlns:style:1.0",
      "number": "urn:oasis:names:tc:opendocument:xmlns:datastyle:1.0"}


class Refused(Exception):
    def __init__(self, code, message):
        self.code, self.message = code, message


def refuse(code, message):
    raise Refused(code, message)


def q(prefix, name):
    return "{" + NS[prefix] + "}" + name


def xml(data):
    # These source formats use XML. Do not permit entity expansion, DTDs or a
    # second encoding that hides declarations from the preflight scan.
    try:
        text = data.decode("utf-8-sig")
    except UnicodeError:
        refuse("invalid_xml", "Save workbook XML as UTF-8 and upload again.")
    if "\x00" in text or re.search(r"<!\s*(DOCTYPE|ENTITY)", text, re.I):
        refuse("unsafe_xml", "Workbook XML declarations or entities are not supported.")
    return ET.fromstring(text)


def container(data, suffix):
    if not zipfile.is_zipfile(io.BytesIO(data)):
        refuse("source_mismatch", "The file content does not match its workbook extension.")
    z = zipfile.ZipFile(io.BytesIO(data))
    infos = z.infolist()
    names = [i.filename for i in infos]
    if len(infos) > 2048 or len(set(n.lower() for n in names)) != len(names):
        refuse("container_limit", "Workbook has too many or duplicate parts.")
    total = 0
    for item in infos:
        total += item.file_size
        if item.flag_bits & 1:
            refuse("encrypted", "Password-protected workbooks are not supported. Export an unencrypted copy.")
        if (total > MAX_EXPANDED or (item.file_size > 1_000_000 and
                item.file_size > 200 * max(1, item.compress_size))):
            refuse("container_limit", "Workbook expansion exceeds the safe import limit.")
        if ".." in Path(item.filename).parts or item.filename.startswith("/"):
            refuse("invalid_container", "Workbook contains an invalid part name.")
        if item.filename.endswith(".xml"):
            # Audit every XML part before either library opens the source.
            xml(z.read(item))
    if suffix == ".ods":
        if "mimetype" not in names or z.read("mimetype") != b"application/vnd.oasis.opendocument.spreadsheet":
            refuse("source_mismatch", "This file is not an OpenDocument spreadsheet.")
        if "content.xml" not in names:
            refuse("invalid_container", "Workbook is missing its spreadsheet content.")
        if "META-INF/manifest.xml" in names and b"encryption-data" in z.read("META-INF/manifest.xml"):
            refuse("encrypted", "Password-protected workbooks are not supported.")
    elif suffix == ".xlsb":
        if "xl/workbook.bin" not in names:
            refuse("source_mismatch", "This file is not an Excel Binary (.xlsb) workbook.")
        if any(n.startswith(("xl/externalLinks/", "xl/queryTables/")) or n == "xl/connections.bin" for n in names):
            refuse("external_link", "Remove external workbook links before importing rates.")
    else:
        content = z.read("[Content_Types].xml")
        if b"application/vnd.ms-excel.sheet.macroEnabled.main+xml" not in content or "xl/workbook.xml" not in names:
            refuse("source_mismatch", "This file is not an XLSM data workbook.")
        if any(n.startswith(("xl/externalLinks/", "xl/queryTables/")) or n == "xl/connections.xml" for n in names):
            refuse("external_link", "Remove external workbook links before importing rates.")
    return z


def meta(value, number_format=None):
    if isinstance(value, (datetime.date, datetime.time, datetime.timedelta)):
        refuse("date_cell", "Date/time cells are not library rates. Export explicit values.")
    if isinstance(value, str) and (len(value) > 10000 or value.strip() in ERRORS):
        refuse("invalid_cell", "Workbook contains an error or an oversized cell. Correct it before importing.")
    if isinstance(value, float) and not math.isfinite(value):
        refuse("invalid_cell", "Workbook contains a non-finite value.")
    return {"raw_type": "empty" if value in (None, "") else
            "boolean" if isinstance(value, bool) else "numeric" if isinstance(value, (int, float)) else "str",
            "number_format": number_format, "formatted_text": None,
            "formula_present": False, "cached_formula_value": False}


def numeric_format_supported(fmt):
    """Do not mistake arbitrary currency/unit display text for a USD rate."""
    if fmt.casefold() == "general":
        return True
    allowed = set('0123456789#.,;% +-()$_*?\\/Ee')
    for text in re.findall(r'"([^\"]*)"', fmt):
        if text not in ("USD", "US$") and any(c not in allowed for c in text):
            return False
    fmt = re.sub(r'"[^\"]*"', '', fmt)
    for token in re.findall(r'\[([^\]]+)\]', fmt):
        if token.casefold() in {"black", "blue", "cyan", "green", "magenta", "red", "white", "yellow"}:
            continue
        if re.fullmatch(r'[<>=0-9.+-]+', token):
            continue
        if token.startswith('$') and token[1:].split('-', 1)[0] in ('', '$', 'USD'):
            continue
        return False
    fmt = re.sub(r'\[[^\]]+\]', '', fmt)
    return all(c in allowed for c in fmt)


def ods_audit(z, selected, header, max_rows):
    root = xml(z.read("content.xml"))
    if any(e.tag.rsplit("}", 1)[-1] in {"table-source", "dde-source", "database-source-query",
            "database-source-sql", "database-source-table"} for e in root.iter()):
        refuse("external_link", "Remove external data sources before importing cached workbook values.")
    sheets = list(root.iter(q("table", "table")))
    names = [s.get(q("table", "name"), "") for s in sheets]
    if not 0 < len(names) <= MAX_SHEETS or len(set(names)) != len(names) or any(not n or len(n) > 200 for n in names):
        refuse("sheet_limit", "Workbook needs 1–32 uniquely named worksheets.")
    name = selected or names[0]
    if name not in names:
        refuse("missing_sheet", "Choose an existing worksheet.")
    if selected is None:
        return names, name, None
    sheet = sheets[names.index(name)]
    if any(e is not sheet for e in sheet.iter(q("table", "table"))):
        refuse("nested_table", "Nested spreadsheet tables are not supported for library imports.")
    styles = {}
    zero_formats = {}
    format_types = {}
    for doc in [root] + ([xml(z.read("styles.xml"))] if "styles.xml" in z.namelist() else []):
        for elem in doc.iter():
            if elem.tag.startswith("{" + NS["number"] + "}") and elem.tag.endswith("-style"):
                format_types[elem.get(q("style", "name"))] = elem.tag.rsplit("}", 1)[-1]
        for style in doc.iter(q("style", "style")):
            styles[style.get(q("style", "name"))] = (style.get(q("style", "data-style-name")), style.get(q("style", "parent-style-name")))
        for fmt in doc.iter(q("number", "number-style")):
            number = fmt.find(q("number", "number"))
            # Only the simple all-zero integer format is unambiguous.
            if number is not None and len(fmt) == 1 and number.get(q("number", "decimal-places"), "0") == "0":
                digits = int(number.get(q("number", "min-integer-digits"), "1"))
                if 1 < digits <= 100:
                    zero_formats[fmt.get(q("style", "name"))] = "0" * digits
    def data_style(name):
        seen = set()
        while name:
            if name in seen or name not in styles:
                refuse("ambiguous_style", "A cell style cannot be resolved. Export explicit values and retry.")
            seen.add(name)
            fmt, name = styles[name]
            if fmt:
                return fmt
        return None

    def blank(cell):
        # LibreOffice and Excel pad every saved sheet with empty repeated cells and rows out to the sheet's edge
        # (1024 columns, a million rows): padding with no type, text, formula or span holds nothing to import
        return (cell.get(q("office", "value-type")) is None and cell.get(q("table", "formula")) is None
                and not cell.findall(q("text", "p")) and not any(
                    int(cell.get(q("table", key), "1")) > 1 for key in ("number-columns-spanned", "number-rows-spanned")))

    column_styles = []
    for col in sheet.iter(q("table", "table-column")):
        repetitions = int(col.get(q("table", "number-columns-repeated"), "1"))
        if repetitions < 1:
            refuse("column_limit", "Imports are limited to 100 columns; remove unused repeated columns.")
        # a column definition past the limit only matters if a cell there holds a value (checked per cell below)
        column_styles.extend([col.get(q("table", "default-cell-style-name"))] * max(0, min(repetitions, MAX_COLUMNS - len(column_styles))))
    cells, percents, texts, info = {}, [], [], []
    row_number = 0
    for row in sheet.iter(q("table", "table-row")):
        repeat = int(row.get(q("table", "number-rows-repeated"), "1"))
        if repeat < 1:
            refuse("row_limit", "Imports are limited to 20000 rows; remove unused repeated rows.")
        row_cells = [c for c in row if c.tag in (q("table", "table-cell"), q("table", "covered-table-cell"))]
        if all(blank(c) for c in row_cells):
            row_number += repeat   # empty rows (the sheet's padding included) hold nothing; never counted as rows
            continue
        if row_number + repeat > max_rows + header:
            refuse("row_limit", "Imports are limited to 20000 rows; remove unused repeated rows.")
        if row.get(q("table", "visibility"), "visible") != "visible":
            info.append("Hidden rows are included in this preview.")
        col = 0
        for cell in row:
            if cell.tag not in (q("table", "table-cell"), q("table", "covered-table-cell")):
                continue
            repetitions = int(cell.get(q("table", "number-columns-repeated"), "1"))
            if repetitions >= 1 and col + repetitions > MAX_COLUMNS and blank(cell):
                break   # the row's padding out to the sheet's edge
            if repetitions < 1 or col + repetitions > MAX_COLUMNS:
                refuse("column_limit", "Imports are limited to 100 columns; remove unused repeated columns.")
            if cell.get(q("table", "formula")):
                refuse("formula_cell", "Formula cells are not imported. Export their checked values first.")
            if any(int(cell.get(q("table", key), "1")) > 1 for key in ("number-columns-spanned", "number-rows-spanned")) and row_number + repeat >= header:
                refuse("merged_cell", "Unmerge cells in the header and data rows before importing.")
            typ = cell.get(q("office", "value-type"))
            style_name = (cell.get(q("table", "style-name")) or row.get(q("table", "default-cell-style-name"))
                          or (column_styles[col] if col < len(column_styles) else None))
            if (repetitions > 1 and not cell.get(q("table", "style-name"))
                    and not row.get(q("table", "default-cell-style-name"))
                    and len(set(column_styles[col:col + repetitions])) > 1):
                refuse("ambiguous_style", "Repeated cells cross different column formats. Expand them before importing.")
            resolved_style = data_style(style_name)
            format_type = format_types.get(resolved_style)
            if format_type in ("date-style", "time-style"):
                refuse("date_cell", "Date/time cells are not library rates. Export explicit values.")
            # an empty cell in a column formatted as % or currency has no value type and nothing to disagree with
            if typ is not None and (format_type == "percentage-style" and typ != "percentage"
                                    or format_type == "currency-style" and typ != "currency"):
                refuse("ambiguous_cell", "Cell formatting and its stated value type disagree. Export explicit values.")
            if typ in ("date", "time", "boolean"):
                if typ != "boolean":
                    refuse("date_cell", "Date/time cells are not library rates. Export explicit values.")
                boolean = cell.get(q("office", "boolean-value"))
                if boolean not in ("true", "false", "1", "0"):
                    refuse("invalid_cell", "A boolean cell has no valid true/false value. Correct it before importing.")
                value = boolean in ("true", "1")
            elif typ in ("float", "percentage", "currency"):
                if typ == "currency" and cell.get(q("office", "currency")) != "USD":
                    refuse("currency", "Only USD rates can be imported; mixed/other currencies need explicit conversion.")
                numeric_text = cell.get(q("office", "value"), "nan")
                value = float(numeric_text)
                if len(numeric_text) > 100 or not math.isfinite(value) or Decimal(str(value)) != Decimal(numeric_text):
                    refuse("numeric_precision", "A number cannot be read without losing precision. Use a text identifier or an explicit rounded rate.")
            elif typ in (None, "string"):
                value = "\n".join("".join(p.itertext()) for p in cell.findall(q("text", "p")))
                if typ is None and value:
                    refuse("ambiguous_cell", "A non-empty cell has no explicit value type. Export explicit typed values.")
            else:
                refuse("unsupported_cell", "Workbook contains an unsupported cell type.")
            fmt = zero_formats.get(resolved_style)
            metadata = meta(value, fmt)
            for r in range(row_number + 1, row_number + repeat + 1):
                for c in range(col + 1, col + repetitions + 1):
                    if len(cells) >= MAX_CELLS:
                        refuse("cell_limit", "Workbook exceeds the 500000-cell import limit.")
                    cells[r, c] = (value, metadata)
                    if typ == "percentage":
                        percents.append([r, c - 1])
                    if fmt and isinstance(value, (int, float)) and not isinstance(value, bool) and value >= 0 and value.is_integer():
                        texts.append([r, c - 1, str(int(value)).zfill(len(fmt))])
            col += repetitions
        row_number += repeat
    return names, name, (cells, percents, texts, sorted(set(info)))


def xlsm_audit(data, selected, header, max_rows, z):
    import openpyxl
    from openpyxl.styles.numbers import is_date_format
    book = openpyxl.load_workbook(io.BytesIO(data), read_only=True, data_only=False, keep_links=False, keep_vba=False)
    try:
        names = book.sheetnames
        if not 0 < len(names) <= MAX_SHEETS or any(len(n) > 200 for n in names):
            refuse("sheet_limit", "Workbook exceeds the 32-sheet import limit.")
        name = selected or (book.active.title if book.active else names[0])
        if name not in names:
            refuse("missing_sheet", "Choose an existing worksheet.")
        if selected is None:
            return names, name, None
        sheet = book[name]
        workbook = xml(z.read("xl/workbook.xml"))
        ns = "{http://schemas.openxmlformats.org/spreadsheetml/2006/main}"
        relns = "{http://schemas.openxmlformats.org/officeDocument/2006/relationships}"
        sheet_id = next(s.get(relns + "id") for s in workbook.iter(ns + "sheet") if s.get("name") == name)
        relations = xml(z.read("xl/_rels/workbook.xml.rels"))
        target = next(r.get("Target") for r in relations if r.get("Id") == sheet_id)
        target = target.lstrip("/") if target.startswith("/") else "xl/" + target
        sheet_xml = xml(z.read(target))
        for cell in sheet_xml.iter(ns + "c"):
            if cell.get("t") == "b" and cell.findtext(ns + "v") not in ("0", "1"):
                refuse("invalid_cell", "A boolean cell has no valid true/false value. Correct it before importing.")
        from openpyxl.utils.cell import range_boundaries
        for merge in sheet_xml.iter(ns + "mergeCell"):
            if range_boundaries(merge.get("ref"))[3] >= header:
                refuse("merged_cell", "Unmerge cells in the header and data rows before importing.")
        if sheet.max_row > max_rows + header or sheet.max_column > MAX_COLUMNS:
            refuse("sheet_limit", "Remove unused formatted rows/columns; imports allow 20000 rows and 100 columns.")
        cells, percents, texts = {}, [], []
        for row in sheet.iter_rows():
            for cell in row:
                if cell.value is None:
                    continue
                if len(cells) >= MAX_CELLS:
                    refuse("cell_limit", "Workbook exceeds the 500000-cell import limit.")
                if cell.data_type in ("f", "e"):
                    refuse("formula_cell" if cell.data_type == "f" else "error_cell", "Formula/error cells are not imported. Export their checked values first.")
                if is_date_format(cell.number_format):
                    refuse("date_cell", "Date/time cells are not library rates. Export explicit values.")
                fmt = re.sub(r'"[^\"]*"|\\.', '', cell.number_format)
                if isinstance(cell.value, (int, float)) and not isinstance(cell.value, bool) and not numeric_format_supported(cell.number_format):
                    refuse("currency", "This currency or custom number format is not supported. Export explicit USD values before importing.")
                cells[cell.row, cell.column] = (cell.value, meta(cell.value, cell.number_format))
                if "%" in fmt and isinstance(cell.value, (int, float)) and not isinstance(cell.value, bool):
                    percents.append([cell.row, cell.column - 1])
                if re.fullmatch(r"0{2,}", fmt) and isinstance(cell.value, (int, float)) and not isinstance(cell.value, bool) and cell.value >= 0 and float(cell.value).is_integer():
                    texts.append([cell.row, cell.column - 1, str(int(cell.value)).zfill(len(fmt))])
        return names, name, (cells, percents, texts, ["VBA is not executed; only audited worksheet data is read."])
    finally:
        book.close()


OLE_MAGIC = b"\xd0\xcf\x11\xe0\xa1\xb1\x1a\xe1"


def xls_run(source, data, selected, header, max_rows, inspect_only, suffix=".xls"):
    """Excel 97-2003 (.xls, BIFF8 in an OLE container) and Excel Binary (.xlsb): what estimating and accounting systems
    export. Calamine reads the values Excel saved, formulas included; binary number formats are not audited, so a
    percent cell arrives as its fraction and a date as its ISO text (the import review asks about a fraction where a
    percent is expected)."""
    if suffix == ".xls" and not data.startswith(OLE_MAGIC):
        refuse("source_mismatch", "The file content does not match its workbook extension.")
    if suffix == ".xlsb":
        container(data, suffix)
        with zipfile.ZipFile(io.BytesIO(data)) as z:
            if "xl/workbook.bin" not in z.namelist():
                refuse("source_mismatch", "This file is not an Excel Binary (.xlsb) workbook.")
    from python_calamine import CalamineWorkbook
    from importlib.metadata import version
    if version("python-calamine") != VERSION:
        refuse("reader_version", "The legacy reader version needs operator verification.")
    with CalamineWorkbook.from_path(source) as book:
        names = list(book.sheet_names)
        if not 0 < len(names) <= MAX_SHEETS or any(len(n) > 200 for n in names):
            refuse("sheet_limit", "Workbook exceeds the 32-sheet import limit.")
        name = selected or names[0]
        if name not in names:
            refuse("missing_sheet", "Choose an existing worksheet.")
        if inspect_only:
            return {"sheets": names, "sheet": name}
        sheet = book.get_sheet_by_name(name)
        if not sheet.end:
            refuse("missing_header", "Choose a header row that exists in the worksheet.")
        if sheet.end[0] >= max_rows + header or sheet.end[1] >= MAX_COLUMNS:
            refuse("sheet_limit", "Worksheet dimensions exceed the import limits.")
        start_col = sheet.start[1] if sheet.start else 0
        # iter_rows already starts at row 1 (leading empty rows included); only the leading columns are left out
        rows = [[""] * start_col + list(values) for values in sheet.iter_rows()]
    if len(rows) < header:
        refuse("missing_header", "Choose a header row that exists in the worksheet.")
    cells = 0
    width = max((len(row) for row in rows), default=0)
    metadata, texts = [], []
    for r, row in enumerate(rows, 1):
        row.extend([""] * (width - len(row)))
        for c, value in enumerate(row):
            if isinstance(value, (datetime.datetime, datetime.date, datetime.time, datetime.timedelta)):
                # a duration cell ("10:10:10.1" elapsed) has no isoformat: its text, as a date's is its ISO text
                value = row[c] = (str(value) if isinstance(value, datetime.timedelta) else value.isoformat()
                                  if not isinstance(value, datetime.datetime) or value.time() else value.date().isoformat())
            elif isinstance(value, float) and not math.isfinite(value):
                refuse("invalid_cell", "Workbook contains a non-finite value.")
            elif isinstance(value, float) and value.is_integer() and abs(value) < 1e15:
                value = row[c] = int(value)
            if isinstance(value, int) and not isinstance(value, bool):
                texts.append([r, c, str(value)])   # a whole number in a code or name column reads as Excel shows it
            if value not in (None, ""):
                cells += 1
                if cells > MAX_CELLS:
                    refuse("cell_limit", "Workbook exceeds the 500000-cell import limit.")
                if isinstance(value, str) and len(value) > 10000:
                    refuse("invalid_cell", "Workbook contains an oversized cell. Correct it before importing.")
                metadata.append([r, c, {"raw_type": "boolean" if isinstance(value, bool) else
                                        "numeric" if isinstance(value, (int, float)) else "str",
                                        "number_format": None, "formatted_text": None,
                                        "formula_present": False, "cached_formula_value": False}])
    return {"sheets": names, "sheet": name, "headers": rows[header - 1],
            "rows": [[r, row] for r, row in enumerate(rows, 1) if r > header and any(v not in (None, "") for v in row)],
            "percent_cells": [], "text_cells": [t for t in texts if t[0] > header], "cell_metadata": metadata,
            "warnings": [("Read from an Excel 97-2003 workbook" if suffix == ".xls" else "Read from an Excel Binary workbook")
                         + ": values as Excel saved them, number formats not checked (a percent shows as its fraction)."],
            "reader": {"name": "python-calamine", "version": VERSION, "format": suffix[1:], "policy": POLICY}}


def run(source, suffix, selected, header, max_rows, inspect_only):
    data = Path(source).read_bytes()
    if len(data) > 10 * 1024 * 1024:
        refuse("source_limit", "Imports are limited to 10 MB.")
    if suffix in (".xls", ".xlsb"):
        return xls_run(source, data, selected, header, max_rows, inspect_only, suffix)
    z = container(data, suffix)
    try:
        auditor = (lambda selected: ods_audit(z, selected, header, max_rows)) if suffix == ".ods" else (lambda selected: xlsm_audit(data, selected, header, max_rows, z))
        names, name, _ = auditor(None)
        if inspect_only:
            return {"sheets": names, "sheet": name}
        names, name, audit = auditor(selected or name)
        cells, percents, texts, warnings = audit
        from python_calamine import CalamineWorkbook
        from importlib.metadata import version
        if version("python-calamine") != VERSION:
            refuse("reader_version", "The legacy reader version needs operator verification.")
        with CalamineWorkbook.from_path(source) as book:
            sheet = book.get_sheet_by_name(name)
            if not sheet.end or sheet.end[0] >= max_rows + header or sheet.end[1] >= MAX_COLUMNS:
                refuse("sheet_limit", "Worksheet dimensions exceed the import limits.")
            start_col = sheet.start[1] if sheet.start else 0
            rows = [[""] * start_col + values for values in sheet.iter_rows()]
        if len(rows) < header:
            refuse("missing_header", "Choose a header row that exists in the worksheet.")
        metadata = []
        width = max((len(row) for row in rows), default=0)
        for r, row in enumerate(rows, 1):
            row.extend([""] * (width - len(row)))
            for c, value in enumerate(row, 1):
                expected, item = cells.get((r, c), ("", meta("")))
                if ((value if value is not None else "") != (expected if expected is not None else "")
                        or isinstance(value, bool) != isinstance(expected, bool)):
                    refuse("reader_disagreement", "Readers disagree on a cell value. Export checked values and retry.")
                if value not in (None, ""):
                    metadata.append([r, c - 1, item])
        if any(value not in (None, "") for (r, c), (value, _) in cells.items() if r > len(rows) or c > width):
            refuse("reader_disagreement", "The reader omitted source cells. Export checked values and retry.")
        return {"sheets": names, "sheet": name, "headers": rows[header - 1],
                "rows": [[r, row] for r, row in enumerate(rows, 1) if r > header and any(v not in (None, "") for v in row)],
                "percent_cells": percents, "text_cells": texts, "cell_metadata": metadata,
                "warnings": warnings + ["All data rows, including hidden rows, are included in this preview."],
                "reader": {"name": "python-calamine", "version": VERSION, "format": suffix[1:], "policy": POLICY}}
    finally:
        z.close()


if __name__ == "__main__":
    # Both allocation before a Python exception and native code run in this
    # process only. Parent also enforces a wall deadline and kills on timeout.
    if resource is not None:  # Windows has no rlimits: the parent's Job Object caps memory, its deadline kills.
        for limit, value in (("RLIMIT_AS", (512 * 1024 * 1024,) * 2), ("RLIMIT_CPU", (15, 16)),
                             ("RLIMIT_FSIZE", (64 * 1024 * 1024,) * 2), ("RLIMIT_CORE", (0, 0))):
            try:
                resource.setrlimit(getattr(resource, limit), value)
            except (AttributeError, ValueError, OSError):
                pass   # macOS refuses RLIMIT_AS below the current size: the parent's deadline still bounds the read
    source, output, suffix, selected, header, max_rows, action = sys.argv[1:]
    try:
        result = run(source, suffix, selected or None, int(header), int(max_rows), action == "inspect")
    except Refused as exc:
        result = {"error": exc.code, "message": exc.message}
    except Exception:
        # Reader exceptions can contain proprietary cell values. Never forward.
        result = {"error": "invalid_workbook", "message": "Workbook could not be read safely. Export an unencrypted values-only workbook and retry."}
    Path(output).write_text(json.dumps(result, allow_nan=False), encoding="utf-8")
