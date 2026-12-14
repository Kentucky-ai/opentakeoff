"""Company setup import (CompanySetup.jsx, steps "Margins and tax" and "Proposals"): read a company's own old proposal or
estimate (PDF, Word or Excel) and offer what it states, so a new company does not retype its markups and standard
language (owner 2026-10-21: markups "import as well"; proposal language "import and have them fill it out if they
dont have one").

Read only, never saved: the route returns what was found, each value with the line it came from, and the wizard shows
them as editable fields the admin saves with the step's own Save. Nothing is invented: a markup is offered only when a
percentage is printed on the same line as its label, and a list only under a heading the document prints. The read is
deterministic text matching, so it costs nothing and gives the same answer every time.
"""
from __future__ import annotations

import io
import re
from pathlib import Path

from fastapi import APIRouter, Depends, File, HTTPException, Request, UploadFile

from deps import current_user, is_real_manager, require_auth

router = APIRouter(dependencies=[Depends(require_auth)])

MAX_BYTES = 15 * 1024 * 1024
MAX_PAGES = 30
MAX_CHARS = 200_000
KINDS = {".pdf", ".docx", ".xlsx"}

# A markup is read only as "<label> … <number>%" on one line. "Markup" converts to the gross margin the estimate uses
# (bid = cost ÷ (1 − margin)): a 20% markup is a 16.67% margin. The line it came from is returned with the value.
_PCT = r"(\d{1,3}(?:\.\d{1,2})?)\s*%"
MARKUP_LABELS = {
    "default_labor_margin_pct": r"labou?r\s+(margin|mark-?up)",
    "default_material_margin_pct": r"materials?\s+(margin|mark-?up)",
    "default_tax_rate_pct": r"(sales\s+tax|tax\s+rate|\btax\b)",
    "default_freight_rate_pct": r"(freight|materials?\s+handling)",
    "default_overhead_pct": r"overhead",
    "default_contingency_pct": r"contingency",
    "default_bond_pct": r"\bbond\b",
}
MARGIN_KEYS = {"default_labor_margin_pct", "default_material_margin_pct"}
LIMITS = {"default_labor_margin_pct": 95.0, "default_material_margin_pct": 95.0}

# Proposal sections: a heading line (optionally "Heading: first item") starts a section; the next heading ends it.
SECTIONS = {
    "standard_inclusions": r"(standard\s+)?(inclusions?|included|this\s+proposal\s+includes|scope\s+includes)",
    "standard_exclusions": r"(standard\s+)?(exclusions?|excluded|not\s+included|this\s+proposal\s+excludes)",
    "warranty_text": r"(warranty|warranties|guarantee)",
    "terms_text": r"(terms(\s+(and|&)\s+conditions)?|payment\s+terms|conditions)",
}
# Every other heading a proposal prints ends the section before it: a bid form's price block, alternates, schedules and
# breakdowns follow the warranty on a real proposal, and were read into it (2026-11-05: one job's $15,566.71 cost
# breakdown and its ADD ALT were offered as the company's warranty).
_ANY_HEADING = re.compile(r"^\s*(" + "|".join(SECTIONS.values()) + r"|(?:add\s+|deduct\s+|bid\s+)?alternates?|clarifications?|"
                          r"(?:general\s+)?notes?|qualifications?(?:\s*(?:&|and)\s*commercial\s+basis)?|acceptance|signature|"
                          r"sincerely|respectfully|pricing|base\s+bid|(?:bid\s+|proposal\s+)?total|bid\s+amount|"
                          r"bid\s+prices?(?:\s*/\s*cost\s+breakdown)?|cost\s+breakdown|bid\s+breakdown.*|"
                          r"materials?\s*(?:&|and)\s*quantities|labou?r|materials?|allowances?|project\s+information|"
                          r"(?:trades\s+bidding\s*/\s*)?scope\s+of\s+work|addenda.*|omissions?\s*/\s*additions?|"
                          r"bid\s+requestor|subcontractor|access,?\s+travel.*|commercial\s+basis)\s*:?\s*$", re.I)
# Bullets as PDFs and Word files extract them: real bullet characters, the symbol-font private-use ones, and the "?" a
# PDF writes for a bullet its font cannot map (seen on a generated proposal, 2026-10-21).
_BULLET = re.compile(r"^\s*(?:[-*?•·▪◦●‣⁃∙]|\(?\d{1,2}[.)]|\(?[a-z][.)])\s+", re.I)
# The client's signature block under the terms: "Accepted by: ________ Date: _____", "Signature: ____", "X_______".
_SIGNATURE = re.compile(r"_{4,}|^\s*(?:accepted|approved|agreed|authorized|acknowledged)(?:\s+(?:and\s+agreed\s+)?(?:by|to))?\s*:"
                        r"|^\s*(?:signature|signed|customer\s+signature|owner\s+signature|print\s+name|by|date)\s*:", re.I)
MAX_ITEMS = 40
MAX_TEXT = 4000
WRAP_CHARS = 90      # a PDF line this long ran to the margin: the next line continues it

# ── company boilerplate vs one job's scope ────────────────────────────────────────────────────────────────────────
# An old proposal is one JOB's proposal: its inclusions name that job's finish tags, products and rooms, its exclusions
# that job's other trades, and its price block that job's dollars. Only what reads the same on every bid is offered as
# the company's standard language; everything else is returned as `dropped`, each with why, for the admin to review
# and add back by hand. Deterministic, like the rest of the read.
_STANDARD_REF = re.compile(r"\b(?:ASTM|ANSI|TCNA|ISO|NFPA|CSI|ADA|NWFA|RFCI|CRI)\s+[A-Z]{0,3}[-\s]?[\d.]+[A-Z]?\b", re.I)
_JOB_SIGNS = (
    ("a price", re.compile(r"\$\s?\d|\b\d[\d,]*\.\d{2}\b(?=\s*(?:/|per|$))")),
    ("a finish tag or sheet", re.compile(r"\b(?:[A-Z]{1,4}-\d{1,3}(?:\.\d{1,2})?[A-Z]?|(?:CPT|LVT|LVP|VCT|VT|TL|RB|WB|PT|CT|WT|"
                                         r"SV|RF|ST|TR|FT|PRT|EP|SC|WC|RES|QT|BT|MT|SPT|PC|POR|CB|RT|RS|WD|ACT|[A-Z]{2,4})\d{1,2}[A-Z]?|"
                                         r"[A-Z]{1,2}\d{0,2}\.\d{1,2})\b")),
    ("a room number", re.compile(r"\b(?:rooms?|toilet|office|corridor|restroom|lobby|unit|units|suite|area|reception|"
                                 r"service|manager|kitchen|bath|bedroom|closet|stair|porch|break|conference|storage|"
                                 r"[A-Z][a-z]+(?:/[A-Z][a-z]+)?)\s+#?\d{2,4}[A-Z]?\b|\b\d{3}[A-Z]?\s*[/,&]\s*\d{3}[A-Z]?\b")),
    ("a product or manufacturer", re.compile(
        r"\b(?:Daltile|Dal-Tile|American\s+Olean|Marazzi|Mapei|Laticrete|Custom\s+Building|TEC|Ardex|Schluter|Roppe|"
        r"Johnsonite|Tarkett|Mannington|Armstrong|Shaw|Patcraft|Mohawk|Interface|Milliken|Tandus|J\+J|Gerflor|Forbo|"
        r"Nora|Altro|Polyflor|Karndean|Amtico|COREtec|MSI|Emser|Florim|Crossville|Silikal|Stonhard|Sika|Koster|Uzin|"
        r"Taylor|XL\s+Brands|Henry|Bostik|Ecore|Dodge|Burke|Flexco|Metroflor|Teknoflor|Merola|Bedrosians|Arizona\s+Tile)\b"
        r"|\b[A-Z]{2,}\d{3,}[A-Z0-9]*\b", re.I)),
    ("an alternate", re.compile(r"\b(?:add|deduct)\s+alt(?:ernate)?\b|\balternate\s*(?:no\.?\s*)?\d", re.I)),
    ("a reference to this proposal", re.compile(r"\b(?:exclusions?|alternates?|qualifications?|inclusions?|allowances?)\s+(?:above|below)\b|"
                                                r"\bsee\s+(?:qualifications|alternates?|exclusions)\b", re.I)),
    ("an addendum, RFI or date", re.compile(r"\b(?:addend(?:um|a)|RFI|ITB|bid\s+due)\b|\b\d{1,2}/\d{1,2}/\d{2,4}\b|"
                                            r"\b(?:19|20)\d{2}-\d{2}-\d{2}\b", re.I)),
    ("a quantity", re.compile(r"\b\d[\d,]*(?:\.\d+)?\s*(?:SF|SY|LF|EA|sq\.?\s*ft|lin\.?\s*ft|cartons?|ctn)\b", re.I)),
)


def job_specific(text: str, project_words: tuple[str, ...] = ()) -> str | None:
    """Why `text` belongs to one job and not the company's standard language, or None when it reads the same on every
    bid. A standard's number ("ASTM F710") is not a tag."""
    flat = _STANDARD_REF.sub(" ", str(text or ""))
    for why, pattern in _JOB_SIGNS:
        if pattern.search(flat):
            return why
    low = flat.lower()
    for word in project_words:
        if len(word) >= 4 and word.lower() in low:
            return "the project's name"
    return None


def _joined(items: list[str]) -> list[str]:
    """A PDF wraps a long item over several lines: a line that is not a new bullet continues the line before it when
    that line ran to the margin, or when it starts in lowercase or with a dash."""
    out: list[str] = []
    prev = ""
    for raw in items:
        line = raw.strip()
        if not line:
            continue
        bullet = bool(_BULLET.match(line))
        wrapped = len(prev) >= WRAP_CHARS and not prev.endswith((".", ";", ":", ")", "!", "?"))
        if out and not bullet and (wrapped or line[0].islower() or line[0] in "—–(&"):
            out[-1] = f"{out[-1]} {line}"
        else:
            out.append(line)
        prev = line
    return out


def _project_words(text: str) -> tuple[str, ...]:
    """The words of the project's name, where the document labels it ("Project" over its value, "Project: …")."""
    lines = [" ".join(l.split()) for l in text.splitlines()]
    for i, line in enumerate(lines):
        m = re.match(r"^(?:project(?:\s+name)?|title)\s*:?\s*(.*)$", line, re.I)
        if not m:
            continue
        value = m.group(1).strip() or (lines[i + 1] if i + 1 < len(lines) else "")
        if 3 <= len(value) <= 120 and not _ANY_HEADING.match(value):
            stop = {"the", "and", "for", "new", "project", "building", "phase", "store", "office", "inc", "llc"}
            return tuple(w for w in re.findall(r"[A-Za-z][A-Za-z'&-]{3,}", value) if w.lower() not in stop)
    return ()


def document_text(name: str, data: bytes) -> str:
    """The plain text of a PDF, Word or Excel document, in reading order. Raises ValueError for anything else."""
    suffix = Path(name or "").suffix.lower()
    if suffix not in KINDS:
        raise ValueError("Upload a PDF, Word (.docx) or Excel (.xlsx) file.")
    if suffix == ".pdf":
        import pdfdoc
        try:
            with pdfdoc.open_pdf(data) as doc:
                text = "\n".join(doc[i].get_text() for i in range(min(len(doc), MAX_PAGES)))
        except Exception as error:  # noqa: BLE001 - a damaged file is the person's to replace
            raise ValueError("That PDF could not be read.") from error
    elif suffix == ".docx":
        from docx import Document
        try:
            doc = Document(io.BytesIO(data))
        except Exception as error:  # noqa: BLE001
            raise ValueError("That Word file could not be read.") from error
        parts = [p.text for p in doc.paragraphs]
        for table in doc.tables:
            parts += [" ".join(c.text.strip() for c in row.cells if c.text.strip()) for row in table.rows]
        text = "\n".join(parts)
    else:
        import openpyxl
        try:
            wb = openpyxl.load_workbook(io.BytesIO(data), read_only=True, data_only=True)
        except Exception as error:  # noqa: BLE001
            raise ValueError("That Excel file could not be read.") from error
        rows = []
        for ws in wb.worksheets:
            for row in ws.iter_rows(values_only=True):
                cells = [_cell(v) for v in row if v not in (None, "")]
                if cells:
                    rows.append(" ".join(cells))
        wb.close()
        text = "\n".join(rows)
    return text[:MAX_CHARS]


def _cell(v) -> str:
    # A spreadsheet stores 30% as 0.3 in a percent-formatted cell; data_only gives the number, so a fraction beside a
    # label is not read as a percent (it would be a guess). Only text that prints the % sign counts.
    return str(v).strip()


def read_markups(text: str) -> dict:
    """{settings key: {"value": percent, "evidence": the line, "converted_from_markup": bool}} for each markup the text
    prints as a percentage on the same line as its label. Absent keys were not found."""
    out: dict = {}
    for line in text.splitlines():
        flat = " ".join(line.split())
        if not flat or len(flat) > 200:
            continue
        for key, label in MARKUP_LABELS.items():
            if key in out:
                continue
            m = re.search(label + r"[^%\d\n]{0,40}?" + _PCT, flat, re.I)
            if not m:
                continue
            value = float(m.group(m.lastindex))
            converted = False
            if key in MARGIN_KEYS and re.search(r"mark-?up", m.group(1) or "", re.I):
                value = round(value / (100 + value) * 100, 2)
                converted = True
            if not 0 <= value <= LIMITS.get(key, 100.0):
                continue
            out[key] = {"value": value, "evidence": flat, "converted_from_markup": converted}
    return out


def read_proposal(text: str) -> dict:
    """The proposal language the document prints under its own headings, plus "valid for N days" when stated."""
    lines = [" ".join(raw.split()) for raw in text.splitlines()]
    out: dict = {}
    current = None
    found: dict[str, list[str]] = {}
    for line in lines:
        if not line:
            continue
        head, rest = _heading(line)
        if head is not None:
            current = head if head not in found else None   # a second "Exclusions" heading is not merged into the first
            if current:
                found[current] = []
                if rest:
                    found[current].append(rest)
            continue
        if _ANY_HEADING.match(line) or _SIGNATURE.search(line):
            current = None   # an acceptance block ("Accepted by: ____ Date: ____") is the client's, never the terms
            continue
        if current:
            found[current].append(line)
    for key, items in found.items():
        if key in ("standard_inclusions", "standard_exclusions"):
            clean = [_BULLET.sub("", x).strip() for x in _joined(items)]
            clean = [x for x in clean if x][:MAX_ITEMS]
            if clean:
                out[key] = clean
        else:
            body = "\n".join(_joined(items)).strip()[:MAX_TEXT]
            if body:
                out[key] = body
    m = re.search(r"valid\s+for\s+(\d{1,3})\s+(?:calendar\s+)?days", text, re.I)
    if m and 0 < int(m.group(1)) <= 365:
        out["proposal_valid_days"] = int(m.group(1))
    return out


def split_proposal(found: dict, text: str = "") -> tuple[dict, list[dict]]:
    """(the company's standard language, what was left out as one job's) from read_proposal's result. Lists keep their
    reusable items; warranty and terms keep their reusable lines. Each dropped piece: {key, text, why}."""
    words = _project_words(text) if text else ()
    keep: dict = {}
    dropped: list[dict] = []
    for key, value in found.items():
        if key in ("standard_inclusions", "standard_exclusions"):
            items = []
            for item in value:
                why = job_specific(item, words)
                if why:
                    dropped.append({"key": key, "text": item, "why": why})
                else:
                    items.append(item)
            if items:
                keep[key] = items
        elif key in ("warranty_text", "terms_text"):
            lines = []
            for line in str(value).splitlines():
                why = job_specific(line, words)
                if why:
                    dropped.append({"key": key, "text": line, "why": why})
                else:
                    lines.append(line)
            body = "\n".join(lines).strip()
            if body:
                keep[key] = body
        else:
            keep[key] = value
    return keep, dropped


def _heading(line: str) -> tuple[str | None, str]:
    """(section key, text after "Heading:") when the line is one of the four section headings, else (None, "")."""
    for key, pattern in SECTIONS.items():
        m = re.match(r"^\s*" + pattern + r"\s*:?\s*$", line, re.I)
        if m:
            return key, ""
        m = re.match(r"^\s*" + pattern + r"\s*:\s*(.+)$", line, re.I)
        if m and len(line) < 300:
            return key, m.group(m.lastindex).strip()
    return None, ""


@router.post("/api/company/setup/import")
async def setup_import(request: Request, file: UploadFile = File(...)) -> dict:
    """Read an old proposal or estimate and return the markups and proposal language it states. Saves nothing."""
    current_user(request)
    if not is_real_manager(request):
        raise HTTPException(status_code=403, detail="company admins only")
    data = await file.read(MAX_BYTES + 1)
    if len(data) > MAX_BYTES:
        raise HTTPException(status_code=413, detail="That file is over 15 MB; upload the proposal or estimate itself.")
    try:
        text = document_text(file.filename or "", data)
    except ValueError as error:
        raise HTTPException(status_code=422, detail=str(error)) from None
    markups = read_markups(text)
    # the company's standard language only; one job's tags, products, rooms, prices and alternates come back apart,
    # each with why, for the admin to review (never filled in for them)
    proposal, dropped = split_proposal(read_proposal(text), text)
    return {"file": Path(file.filename or "").name, "markups": markups, "proposal": proposal, "dropped": dropped,
            "found": len(markups) + len(proposal), "read_chars": len(text)}
