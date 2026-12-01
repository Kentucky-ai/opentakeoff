"""CSV formula safety: customer text stays text; typed numeric cells stay numbers."""
import csv
import io
import re

# Characters XML 1.0 cannot carry (OOXML parts are XML): PDF text extraction can produce them.
XML_ILLEGAL = re.compile("[\x00-\x08\x0b\x0c\x0e-\x1f\ufffe\uffff]")


def xml_safe(value):
    """Drop characters a .xlsx/.docx part cannot hold; other values pass through unchanged."""
    return XML_ILLEGAL.sub("", value) if isinstance(value, str) else value


def cell(value):
    if isinstance(value, str):
        first = value.lstrip(" \t\r\n\ufeff")
        if first.startswith(("=", "+", "-", "@")) or value.startswith(("\t", "\r", "\n")):
            return "'" + value
    return value


def write(rows):
    output = io.StringIO(newline="")
    writer = csv.writer(output)
    for row in rows:
        writer.writerow([cell(v) for v in row])
    return output.getvalue()
