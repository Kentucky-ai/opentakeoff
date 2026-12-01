"""Original synthetic OpenDocument/XLSM fixtures; no customer workbook or macros."""
import io
import zipfile
from xml.sax.saxutils import escape

from openpyxl import Workbook


def ods(sheets, *, malformed_cell="", repeated_rows=1, repeated_columns=1):
    """Cells are literals, or (type, value, extra attributes) for adversarial cases."""
    tables = []
    for name, rows in sheets:
        content = []
        for values in rows:
            cells = []
            for value in values:
                if isinstance(value, tuple):
                    typ, value, extra = value
                else:
                    typ, extra = ("boolean" if isinstance(value, bool) else "float" if isinstance(value, (int, float)) else "string"), ""
                if typ == "string":
                    body = f'<text:p>{escape(str(value))}</text:p>'
                    attrs = ''
                elif typ == "boolean":
                    body = ''
                    attrs = f' office:boolean-value="{str(value).lower()}"'
                else:
                    body = ''
                    attrs = f' office:value="{value}"'
                cells.append(f'<table:table-cell office:value-type="{typ}"{attrs} {extra}>{body}</table:table-cell>')
            content.append('<table:table-row>' + ''.join(cells) + '</table:table-row>')
        if malformed_cell:
            content.append(f'<table:table-row table:number-rows-repeated="{repeated_rows}"><table:table-cell table:number-columns-repeated="{repeated_columns}" {malformed_cell}/></table:table-row>')
        tables.append(f'<table:table table:name="{escape(name)}">' + ''.join(content) + '</table:table>')
    source = '''<?xml version="1.0" encoding="UTF-8"?>
<office:document-content xmlns:office="urn:oasis:names:tc:opendocument:xmlns:office:1.0"
 xmlns:table="urn:oasis:names:tc:opendocument:xmlns:table:1.0"
 xmlns:text="urn:oasis:names:tc:opendocument:xmlns:text:1.0"
 xmlns:style="urn:oasis:names:tc:opendocument:xmlns:style:1.0"
 xmlns:number="urn:oasis:names:tc:opendocument:xmlns:datastyle:1.0" office:version="1.2">
<office:automatic-styles>
 <number:number-style style:name="z4"><number:number number:decimal-places="0" number:min-integer-digits="4"/></number:number-style>
 <style:style style:name="code" style:family="table-cell" style:data-style-name="z4"/>
</office:automatic-styles><office:body><office:spreadsheet>''' + ''.join(tables) + '''</office:spreadsheet></office:body></office:document-content>'''
    out = io.BytesIO()
    with zipfile.ZipFile(out, "w", compression=zipfile.ZIP_DEFLATED) as z:
        z.writestr("mimetype", "application/vnd.oasis.opendocument.spreadsheet", compress_type=zipfile.ZIP_STORED)
        z.writestr("content.xml", source)
        z.writestr("META-INF/manifest.xml", '''<manifest:manifest xmlns:manifest="urn:oasis:names:tc:opendocument:xmlns:manifest:1.0"><manifest:file-entry manifest:full-path="/" manifest:media-type="application/vnd.oasis.opendocument.spreadsheet"/></manifest:manifest>''')
    return out.getvalue()


def xlsm(rows, *, formats=None, macro=False):
    book = Workbook()
    book.active.title = "Costs"
    for row in rows:
        book.active.append(row)
    for address, fmt in (formats or {}).items():
        book.active[address].number_format = fmt
    out = io.BytesIO()
    book.save(out)
    book.close()
    result = io.BytesIO()
    with zipfile.ZipFile(io.BytesIO(out.getvalue())) as old, zipfile.ZipFile(result, "w", compression=zipfile.ZIP_DEFLATED) as new:
        for name in old.namelist():
            data = old.read(name)
            if name == "[Content_Types].xml":
                data = data.replace(b"application/vnd.openxmlformats-officedocument.spreadsheetml.sheet.main+xml",
                                    b"application/vnd.ms-excel.sheet.macroEnabled.main+xml")
            new.writestr(name, data)
        if macro:
            # Intentionally inert bytes, not a real or executable VBA project.
            new.writestr("xl/vbaProject.bin", b"Fictional inert macro-container fixture")
    return result.getvalue()
