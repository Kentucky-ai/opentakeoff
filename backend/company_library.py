"""Company Library — the customer company's own bid sheets and document templates.

Every project's exports read from here: the bid sheet (.xlsx the company already uses,
plus a mapping that says which cells mean what), estimate templates (cost groups,
default add-on lines, markups, rounding), proposal templates and RFI templates
(markdown with {{merge_fields}}). The letterhead logo is the company logo from
Settings → Company.

Storage is plain files under ``WORKSPACE/library`` — the workspace is already one per
tenant, so nothing here is shared across companies:

    library/
      bidsheets/<id>/workbook.xlsx   the uploaded file, byte-for-byte
      bidsheets/<id>/meta.json       name, original filename, who/when
      bidsheets/<id>/mapping.json    which cells / columns the export fills
      templates.json                 {"estimate": [...], "proposal": [...], "rfi": [...]}
      defaults.json                  {"bidsheet": id, "estimate": id, ...} — "builtin" when unset

The built-in items (id ``builtin``) are code, not files: they always exist, cannot be
edited or deleted, and are what every export uses until the company adds its own.

Nothing in here evaluates user content. Uploaded workbooks are checked as zip
containers before openpyxl ever parses them, templates are rendered by
``library_render`` (a {{field}} substituter that escapes everything), and estimate
quantity formulas go through a whitelisted arithmetic evaluator, never ``eval``.
"""
from __future__ import annotations

from collab import workspace as shared_workspace

import io
import json
import math
import os
import re
import threading
import uuid
import zipfile
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

import config
from formulas import FORMULA_NAMES, FormulaError
from formulas import eval_formula as _eval_formula

KINDS = ("estimate", "proposal", "rfi", "assembly")
BUILTIN = "builtin"
# A second built-in proposal: the letterhead proposal (library_render.LETTERHEAD_PROPOSAL), selectable beside the bid
# submittal form; read-only like it, and like it never stored in templates.json.
LETTERHEAD = "letterhead"

MAX_XLSX_BYTES = 10 * 1024 * 1024          # the upload itself
MAX_XLSX_UNZIPPED = 80 * 1024 * 1024       # what the zip may expand to (zip-bomb guard)
MAX_XLSX_MEMBERS = 4000
MAX_TEMPLATE_CHARS = 60_000
MAX_TEMPLATES_PER_KIND = 50
MAX_ASSEMBLIES = 1000   # a GC builds assemblies for every division (library_assemblies)
MAX_BIDSHEETS = 25

_ID = re.compile(r"[a-z0-9]{1,32}")
_CELL = re.compile(r"[A-Z]{1,3}[1-9][0-9]{0,6}")
_COL = re.compile(r"[A-Z]{1,3}")

from collab.workspace import Lock
_LOCK = Lock("company_library")


class LibraryError(Exception):
    """A request the library refuses — carries the HTTP status the route should answer."""

    def __init__(self, status: int, message: str):
        super().__init__(message)
        self.status = status
        self.message = message


# ── paths + json io ───────────────────────────────────────────────────────────

def root() -> Path:
    # config.WORKSPACE_DIR read at CALL time (house convention, see tests/conftest.py)
    return Path(config.WORKSPACE_DIR) / "library"


def _now() -> str:
    return datetime.now(timezone.utc).isoformat()


def _new_id() -> str:
    return uuid.uuid4().hex[:12]


def check_id(item_id: str, *, allow_builtin: bool = True) -> str:
    """Every id that reaches a path comes through here — a traversal attempt is a 404,
    the same answer as an id that simply does not exist."""
    item_id = str(item_id or "")
    if allow_builtin and item_id == BUILTIN:
        return item_id
    if not _ID.fullmatch(item_id):
        raise LibraryError(404, "not found")
    return item_id


def _read_json(p: Path, default):
    from collab import workspace
    if workspace.enabled(): return workspace.read_json(p, default)
    try:
        text = p.read_text()
    except OSError:
        return default
    try:
        return json.loads(text)
    except ValueError:
        pass
    try:   # a damaged file: the save before it (said in a notice), or the default as before (said too: store.read_record)
        import store
        return store.read_record(p, "library", label=f"company library file {p.name}", scope="workspace")
    except Exception:   # noqa: BLE001 - no usable earlier save
        return default


def _write_json(p: Path, data) -> None:
    from collab import workspace
    if workspace.enabled(): return workspace.write_json(p, data)
    import store
    # the save before this one is kept (p.bak); the new bytes are flushed before they replace the old
    workspace.atomic_write(p, json.dumps(data, indent=2).encode(), before_replace=store.keep_previous_save)


def sanitize_filename(name: str, default: str = "file") -> str:
    """A display-safe file name: last path component only, printable, no leading dots,
    at most 80 characters. Never used to build a path — stored files have fixed names."""
    base = re.split(r"[\\/]", str(name or ""))[-1]
    base = re.sub(r"[\x00-\x1f\x7f]", "", base)
    base = re.sub(r"[^A-Za-z0-9 ._()\-&]+", "_", base).strip().lstrip(".")
    base = re.sub(r"\s+", " ", base)
    return (base[:80] or default)


def _clean_name(name: str, fallback: str) -> str:
    s = re.sub(r"[\x00-\x1f\x7f]", "", str(name or "")).strip()
    return re.sub(r"\s+", " ", s)[:80] or fallback


# ── defaults ──────────────────────────────────────────────────────────────────

def _defaults() -> dict:
    d = _read_json(root() / "defaults.json", {})
    return d if isinstance(d, dict) else {}


def default_id(kind: str) -> str:
    """The library item a project uses when it has not picked one."""
    want = _defaults().get(kind) or BUILTIN
    if want == BUILTIN or (kind == "proposal" and want == LETTERHEAD):
        return want
    exists = (_bidsheet_dir(want).joinpath("meta.json").exists() if kind == "bidsheet"
              else any(t["id"] == want for t in _templates().get(kind, [])))
    return want if exists else BUILTIN


def set_default(kind: str, item_id: str) -> None:
    if kind not in ("bidsheet", "estimate", "proposal", "rfi"):
        raise LibraryError(404, "unknown library kind")
    item_id = check_id(item_id)
    if kind == "bidsheet" and item_id != BUILTIN:
        meta = get_bidsheet(item_id)
        if not meta["mapped"]:
            raise LibraryError(409, "map this bid sheet before making it the default")
    elif kind != "bidsheet" and item_id != BUILTIN:
        get_template(kind, item_id)          # 404 when missing
    with _LOCK:
        d = _defaults()
        d[kind] = item_id
        _write_json(root() / "defaults.json", d)


# ── bid sheets: upload validation ─────────────────────────────────────────────

_XLSX_MAIN = "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet.main+xml"


def validate_xlsx(data: bytes, filename: str) -> None:
    """Refuse anything that is not a plain, macro-free .xlsx before openpyxl parses it.

    Checked in order of cost: the name, the size, the zip container (member count, total
    expanded size, compression ratio — a zip bomb is refused before it is inflated), the
    content-types part (a macro-enabled or template workbook declares itself there), and
    any VBA project part. Only then is it opened with openpyxl, which proves it is a
    workbook rather than a zip that merely looks like one."""
    name = sanitize_filename(filename).lower()
    if not name.endswith(".xlsx"):
        if name.endswith((".xlsm", ".xltm", ".xlam", ".xlsb")):
            raise LibraryError(415, "macro-enabled workbooks aren't accepted — save it as a plain .xlsx (Excel Workbook) and upload again")
        raise LibraryError(415, "upload an Excel .xlsx workbook")
    if len(data) > MAX_XLSX_BYTES:
        raise LibraryError(413, f"that workbook is over {MAX_XLSX_BYTES // (1024 * 1024)} MB")
    if not data or not zipfile.is_zipfile(io.BytesIO(data)):
        raise LibraryError(415, "that file isn't a valid .xlsx workbook")
    try:
        zf = zipfile.ZipFile(io.BytesIO(data))
        infos = zf.infolist()
    except zipfile.BadZipFile:
        raise LibraryError(415, "that file isn't a valid .xlsx workbook")
    if len(infos) > MAX_XLSX_MEMBERS:
        raise LibraryError(415, "that workbook has too many parts to be a bid sheet")
    total = 0
    for info in infos:
        total += info.file_size
        if info.compress_size and info.file_size / max(1, info.compress_size) > 200 and info.file_size > 1_000_000:
            raise LibraryError(415, "that workbook doesn't look like a normal spreadsheet")
        low = info.filename.lower()
        if "vbaproject" in low or low.endswith(".bin") and "vba" in low:
            raise LibraryError(415, "that workbook contains macros — save it as a plain .xlsx and upload again")
    if total > MAX_XLSX_UNZIPPED:
        raise LibraryError(413, "that workbook expands to more than a bid sheet should")
    try:
        ctypes = zf.read("[Content_Types].xml").decode("utf-8", "replace")
    except KeyError:
        raise LibraryError(415, "that file isn't a valid .xlsx workbook")
    if "macroEnabled" in ctypes or "vbaProject" in ctypes:
        raise LibraryError(415, "that workbook contains macros — save it as a plain .xlsx and upload again")
    if _XLSX_MAIN not in ctypes:
        raise LibraryError(415, "that file isn't a plain .xlsx workbook (templates and add-ins aren't accepted)")
    try:
        wb = _open_workbook(data)
        wb.close()
    except Exception:
        raise LibraryError(415, "that workbook couldn't be read — open it in Excel, save as .xlsx, and try again")


def _open_workbook(data: bytes, *, data_only: bool = False):
    import openpyxl
    return openpyxl.load_workbook(io.BytesIO(data), data_only=data_only, keep_vba=False, keep_links=False)


# ── bid sheets: store ─────────────────────────────────────────────────────────

def _bidsheet_dir(item_id: str) -> Path:
    return root() / "bidsheets" / check_id(item_id, allow_builtin=False)


def _builtin_bidsheet_meta() -> dict:
    return {"id": BUILTIN, "name": "OpenTakeoff standard bid sheet", "builtin": True,
            "original_filename": "", "size": 0, "uploaded_by": "", "uploaded_at": "",
            "mapped": True, "sheet": "Bid Sheet"}


def add_bidsheet(data: bytes, filename: str, name: str = "", by: str = "") -> dict:
    validate_xlsx(data, filename)
    with _LOCK:
        if len(list_bidsheets()) - 1 >= MAX_BIDSHEETS:
            raise LibraryError(409, f"the library holds up to {MAX_BIDSHEETS} bid sheets — delete one first")
        item_id = _new_id()
        d = _bidsheet_dir(item_id)
        d.mkdir(parents=True, exist_ok=False)
        shared_workspace.write_bytes(d / "workbook.xlsx", data)
        fname = sanitize_filename(filename, "bid-sheet.xlsx")
        meta = {"id": item_id, "name": _clean_name(name or re.sub(r"\.xlsx$", "", fname, flags=re.I), "Bid sheet"),
                "original_filename": fname, "size": len(data), "uploaded_by": by, "uploaded_at": _now()}
        _write_json(d / "meta.json", meta)
    return get_bidsheet(item_id)


def get_bidsheet(item_id: str) -> dict:
    item_id = check_id(item_id)
    if item_id == BUILTIN:
        meta = _builtin_bidsheet_meta()
    else:
        d = _bidsheet_dir(item_id)
        meta = _read_json(d / "meta.json", None)
        if not isinstance(meta, dict):
            raise LibraryError(404, "bid sheet not found")
        mapping = get_mapping(item_id)
        meta = {**meta, "builtin": False, "mapped": mapping_ready(mapping),
                "sheet": (mapping or {}).get("sheet") or ""}
    meta["default"] = default_id("bidsheet") == item_id
    return meta


def list_bidsheets() -> list[dict]:
    out = [get_bidsheet(BUILTIN)]
    base = root() / "bidsheets"
    from collab import workspace
    if workspace.enabled() or base.exists():
        rows = []
        directories = {p.parent for p in workspace.document_paths(base)} if workspace.enabled() else base.iterdir()
        for d in directories:
            if _ID.fullmatch(d.name) and (workspace.read_json(d / "meta.json") if workspace.enabled() else (d / "meta.json").exists()):
                try:
                    rows.append(get_bidsheet(d.name))
                except LibraryError:
                    continue
        out += sorted(rows, key=lambda m: m.get("uploaded_at") or "")
    return out


def rename_bidsheet(item_id: str, name: str) -> dict:
    item_id = check_id(item_id, allow_builtin=False)
    with _LOCK:
        d = _bidsheet_dir(item_id)
        meta = _read_json(d / "meta.json", None)
        if not isinstance(meta, dict):
            raise LibraryError(404, "bid sheet not found")
        meta["name"] = _clean_name(name, meta.get("name") or "Bid sheet")
        _write_json(d / "meta.json", meta)
    return get_bidsheet(item_id)


def delete_bidsheet(item_id: str) -> None:
    item_id = check_id(item_id, allow_builtin=False)
    import shutil
    with _LOCK:
        d = _bidsheet_dir(item_id)
        from collab import workspace
        if not (_read_json(d / "meta.json", None)):
            raise LibraryError(404, "bid sheet not found")
        if workspace.enabled(): workspace.delete_tree(d)
        shutil.rmtree(d, ignore_errors=True)
        dd = _defaults()
        if dd.get("bidsheet") == item_id:
            dd["bidsheet"] = BUILTIN
            _write_json(root() / "defaults.json", dd)


def bidsheet_bytes(item_id: str) -> bytes:
    """The workbook a bid sheet export starts from — the uploaded file, or the built-in
    sheet generated in code (sized for a preview)."""
    item_id = check_id(item_id)
    if item_id == BUILTIN:
        import bidsheet_export
        return bidsheet_export.builtin_workbook_bytes()
    p = _bidsheet_dir(item_id) / "workbook.xlsx"
    from collab import workspace
    if workspace.enabled():
        try: p = workspace.materialize(p)
        except FileNotFoundError: raise LibraryError(404, "bid sheet not found")
    if not p.exists():
        raise LibraryError(404, "bid sheet not found")
    return p.read_bytes()


def bidsheet_path(item_id: str) -> Path:
    item_id = check_id(item_id, allow_builtin=False)
    p = _bidsheet_dir(item_id) / "workbook.xlsx"
    from collab import workspace
    if workspace.enabled():
        try: p = workspace.materialize(p)
        except FileNotFoundError: raise LibraryError(404, "bid sheet not found")
    if not p.exists():
        raise LibraryError(404, "bid sheet not found")
    return p


# ── bid sheets: preview + mapping ─────────────────────────────────────────────

def _display(v) -> str:
    if v is None:
        return ""
    if isinstance(v, float):
        return f"{v:,.4f}".rstrip("0").rstrip(".")
    if isinstance(v, datetime):
        return v.date().isoformat()
    s = str(v)
    return s if len(s) <= 120 else s[:117] + "…"


def preview(item_id: str, sheet: str | None = None, max_rows: int = 80, max_cols: int = 16) -> dict:
    """A grid of what the worksheet holds, for pointing at cells in the mapping step.
    Formulas come back as their text (``=SUM(H12:H40)``) and are flagged, so the user can
    see which totals their sheet already computes."""
    from openpyxl.cell.cell import MergedCell
    from openpyxl.utils import get_column_letter
    item_id = check_id(item_id)
    data = bidsheet_bytes(item_id)
    wb = _open_workbook(data)
    try:
        names = list(wb.sheetnames)
        mapping = get_mapping(item_id) if item_id != BUILTIN else None
        want = sheet or (mapping or {}).get("sheet") or wb.active.title
        if want not in names:
            raise LibraryError(404, "no worksheet by that name")
        ws = wb[want]
        n_rows = min(max(ws.max_row, 1), max_rows)
        n_cols = min(max(ws.max_column, 1), max_cols)
        rows, formulas = [], []
        for r in range(1, n_rows + 1):
            row = []
            for c in range(1, n_cols + 1):
                cell = ws.cell(row=r, column=c)
                if isinstance(cell, MergedCell):
                    row.append("")
                    continue
                v = cell.value
                if isinstance(v, str) and v.startswith("="):
                    formulas.append(f"{get_column_letter(c)}{r}")
                row.append(_display(v))
            rows.append(row)
        return {"id": item_id, "sheets": names, "sheet": want, "rows": rows,
                "columns": [get_column_letter(c) for c in range(1, n_cols + 1)],
                "formulas": formulas, "max_row": ws.max_row, "max_column": ws.max_column,
                "truncated": ws.max_row > n_rows or ws.max_column > n_cols}
    finally:
        wb.close()


HEADER_FIELDS = ("company_name", "company_address", "company_phone", "company_email",
                 "project_name", "project_address", "client_name", "client_contact",
                 "architect", "bid_date", "bid_due_date", "estimator", "plan_date")
LINE_COLUMNS = ("description", "tag", "section", "kind", "qty", "unit", "material",
                "labor", "unit_price", "total", "note")
TOTAL_FIELDS = ("labor_cost", "material_cost", "direct_cost", "labor_bid", "material_bid",
                "travel", "tax", "overhead", "contingency", "bond", "bid_total")


def get_mapping(item_id: str) -> dict | None:
    item_id = check_id(item_id)
    if item_id == BUILTIN:
        import bidsheet_export
        return bidsheet_export.builtin_mapping()
    m = _read_json(_bidsheet_dir(item_id) / "mapping.json", None)
    return m if isinstance(m, dict) else None


def mapping_ready(m: dict | None) -> bool:
    """Enough to export: a worksheet, where the line table starts, and a column to
    write each line's description into."""
    if not m:
        return False
    lines = m.get("lines") or {}
    return bool(m.get("sheet") and lines.get("start_row") and (lines.get("columns") or {}).get("description"))


def normalize_mapping(raw: dict, sheetnames: list[str]) -> dict:
    """Validate a mapping from the editor into its stored shape. Anything malformed is a
    422 naming the field — a bad cell reference is never silently dropped, because the
    export would then quietly leave that field off the sheet."""
    if not isinstance(raw, dict):
        raise LibraryError(422, "mapping must be an object")
    sheet = str(raw.get("sheet") or "")
    if sheet not in sheetnames:
        raise LibraryError(422, "pick a worksheet from this workbook")

    def cell(field, v):
        v = str(v or "").strip().upper().replace("$", "")
        if not v:
            return None
        if not _CELL.fullmatch(v):
            raise LibraryError(422, f"{field}: '{v}' isn't a cell reference like B4")
        return v

    def col(field, v):
        v = str(v or "").strip().upper().replace("$", "")
        if not v:
            return None
        if not _COL.fullmatch(v):
            raise LibraryError(422, f"{field}: '{v}' isn't a column letter like C")
        return v

    header = {}
    for k, v in (raw.get("header") or {}).items():
        if k in HEADER_FIELDS and (ref := cell(k, v)):
            header[k] = ref
    lines_raw = raw.get("lines") or {}
    try:
        start = int(lines_raw.get("start_row") or 0)
        end = int(lines_raw.get("end_row") or 0) or None
    except (TypeError, ValueError):
        raise LibraryError(422, "line table rows must be whole numbers")
    if not 1 <= start <= 100_000:
        raise LibraryError(422, "set the row the line items start on")
    if end is not None and not start <= end <= 100_000:
        raise LibraryError(422, "the last line-item row must be at or below the first")
    columns = {}
    for k, v in (lines_raw.get("columns") or {}).items():
        if k in LINE_COLUMNS and (c := col(k, v)):
            columns[k] = c
    if not columns.get("description"):
        raise LibraryError(422, "pick the column line descriptions go in")
    totals_raw = raw.get("totals") or {}
    mode = "cells" if totals_raw.get("mode") == "cells" else "formulas"
    tcells = {}
    for k, v in (totals_raw.get("cells") or {}).items():
        if k in TOTAL_FIELDS and (ref := cell(k, v)):
            tcells[k] = ref
    return {
        "sheet": sheet,
        "header": header,
        "lines": {"start_row": start, "end_row": end, "columns": columns,
                  "section_rows": bool(lines_raw.get("section_rows")),
                  "prices": "sell" if lines_raw.get("prices") == "sell" else "cost"},
        "totals": {"mode": mode, "cells": tcells if mode == "cells" else {}},
    }


def save_mapping(item_id: str, raw: dict, by: str = "") -> dict:
    item_id = check_id(item_id, allow_builtin=False)
    data = bidsheet_bytes(item_id)
    wb = _open_workbook(data)
    try:
        names = list(wb.sheetnames)
    finally:
        wb.close()
    m = normalize_mapping(raw, names)
    m["saved_by"], m["saved_at"] = by, _now()
    with _LOCK:
        _write_json(_bidsheet_dir(item_id) / "mapping.json", m)
    return m


# ── templates (estimate / proposal / rfi) ────────────────────────────────────

def _templates() -> dict:
    t = _read_json(root() / "templates.json", {})
    return t if isinstance(t, dict) else {}


def builtin_template(kind: str, item_id: str = BUILTIN) -> dict:
    import library_render
    if kind == "proposal" and item_id == LETTERHEAD:
        return {"id": LETTERHEAD, "kind": kind, "name": "Letterhead proposal", "builtin": True,
                "description": ("Included with OpenTakeoff. Letterhead, Base Bid, Alternates, Scope by finish tag "
                                "(product and rooms), Inclusions, Exclusions and Clarifications. Duplicate it to make your own."),
                "body": library_render.LETTERHEAD_PROPOSAL, "doc_title": "Proposal"}
    if kind == "estimate":
        import suites
        # a company that does not bid flooring (company setup) reads trade-neutral section names (owner 2026-10-31)
        flooring = suites.is_on("flooring") and suites.company_bids("flooring")
        body = {"sections": [dict(s) if flooring else {**s, "name": NEUTRAL_SECTION_NAMES.get(s["name"], s["name"])}
                             for s in DEFAULT_SECTIONS], "items": [],
                "markups": {}, "rounding": {}}
    elif kind == "proposal":
        import proposal_export
        body = {"body": library_render.DEFAULT_PROPOSAL, "doc_title": "Bid Submittal Form",
                "layout": proposal_export.clean_layout(proposal_export.DEFAULT_LAYOUT)}
    elif kind == "rfi":
        body = {"body": library_render.DEFAULT_RFI, "numbering": "RFI-{{n:03}}",
                "subject": "{{rfi_number}} — {{project_name}} — {{rfi_title}}",
                "distribution": []}
    elif kind == "assembly":
        body = {"trade": "", "measure_kind": "area", "params": {}, "components": []}
    else:
        raise LibraryError(404, "unknown template kind")
    names = {"estimate": "Standard estimate", "proposal": "Standard proposal", "rfi": "Standard RFI", "assembly": "Blank assembly"}
    return {"id": BUILTIN, "kind": kind, "name": names[kind], "builtin": True,
            "description": "Included with OpenTakeoff. Duplicate it to make your own.", **body}


def list_templates(kind: str) -> list[dict]:
    if kind not in KINDS:
        raise LibraryError(404, "unknown template kind")
    dflt = default_id(kind) if kind != "assembly" else None
    rows = ([builtin_template(kind)] + ([builtin_template(kind, LETTERHEAD)] if kind == "proposal" else [])
            + [{**t, "builtin": False} for t in _templates().get(kind, [])])
    for t in rows:
        t["default"] = t["id"] == dflt
    return rows


def get_template(kind: str, item_id: str) -> dict:
    if kind not in KINDS:
        raise LibraryError(404, "unknown template kind")
    item_id = check_id(item_id)
    if item_id == BUILTIN:
        t = builtin_template(kind)
    elif kind == "proposal" and item_id == LETTERHEAD:
        t = builtin_template(kind, LETTERHEAD)
    else:
        t = next((dict(x) for x in _templates().get(kind, []) if x.get("id") == item_id), None)
        if t is None:
            raise LibraryError(404, "template not found")
        t["builtin"] = False
    t["default"] = kind != "assembly" and default_id(kind) == t["id"]
    return t


def resolve_template(kind: str, item_id: str | None) -> dict:
    """The template an export renders with: the project's pick when it still exists,
    else the library default — never an error, because a deleted template must not
    break a project that chose it."""
    for cand in (item_id, default_id(kind), BUILTIN):
        if not cand:
            continue
        try:
            return get_template(kind, cand)
        except LibraryError:
            continue
    return builtin_template(kind)


def _num(v, lo=0.0, hi=1e9, field="value"):
    if v in (None, ""):
        return None
    try:
        f = float(v)
    except (TypeError, ValueError):
        raise LibraryError(422, f"{field} must be a number")
    if not math.isfinite(f) or f < lo or f > hi:
        raise LibraryError(422, f"{field} must be between {lo:g} and {hi:g}")
    return f


ROLE_NAMES = ("finish", "base", "trim", "transition", "adhesive", "primer", "prep",
              "sundry", "weld_rod", "labor", "addon", "equipment", "subcontract", "other")
DEFAULT_SECTIONS = (
    {"name": "Flooring materials", "roles": ["finish"]},
    {"name": "Base, trim & transitions", "roles": ["base", "trim", "transition"]},
    {"name": "Installation materials", "roles": ["adhesive", "primer", "prep", "sundry", "weld_rod"]},
    {"name": "Labor", "roles": ["labor"]},
    {"name": "Equipment", "roles": ["equipment"]},
    {"name": "Subcontracts", "roles": ["subcontract"]},
    {"name": "General conditions", "roles": ["addon"]},
)
# The built-in sections' names for a company or a bid that is not flooring.
NEUTRAL_SECTION_NAMES = {"Flooring materials": "Materials", "Base, trim & transitions": "Trim & accessories",
                         "Installation materials": "Supporting materials"}
DEFAULT_MARKUPS = {"labor_margin_pct": 30.0, "material_margin_pct": 30.0, "overhead_pct": 0.0,
                   "contingency_pct": 0.0, "bond_pct": 0.0, "tax_rate_pct": 0.0,
                   "freight_rate_pct": 0.0, "profit_pct": 0.0}
ROUND_TO = (0, 1, 10, 50, 100, 500, 1000)
UNITS = ("ls", "ea", "day", "wk", "mo", "hr", "sf", "sy", "lf")


def _normalize_assembly(raw: dict) -> dict:
    """Customer-owned quantity recipes. Costs remain references to the costbook."""
    import costbook
    from formulas import eval_formula as evaluate
    from modules.estimator_guide.engines.takeoff import norm_unit
    from modules.estimator_guide.model import BuildupComponent, Measure
    kind = str(raw.get("measure_kind") or "area")
    if kind not in ("area", "linear", "count", "each", "volume"):
        raise LibraryError(422, "unknown assembly measure kind")
    trade = str(raw.get("trade") or "").strip().lower()
    if len(trade) > 80:
        raise LibraryError(422, "assembly trade is limited to 80 characters")
    if not trade:
        import suites
        if not suites.is_on("flooring"):   # a blank trade means flooring; with that suite off it names nothing
            raise LibraryError(422, "name the assembly's trade (the Flooring suite is off, so a blank trade has no meaning)")
    try:
        measured = Measure(params=raw.get("params") or {}, parameter_metadata=raw.get("parameter_metadata") or {})
        params = measured.params
        from measurement_metadata import ParameterDefinition, UNITS
        declared = raw.get("parameter_definitions") or {}
        if not isinstance(declared, dict):
            raise ValueError("parameter definitions must be a mapping")
        definitions = {key: ParameterDefinition.model_validate(value).model_dump(mode="json") for key, value in declared.items()}
        if len(definitions) > 32:
            raise ValueError("too many parameter definitions")
        Measure(params={key: 0 for key in definitions})  # Existing reserved-name rules.
        from measurement_metadata import CANONICAL
        for key, definition in definitions.items():   # the estimate refuses an input in another unit, so a saved one would never price
            canonical = CANONICAL.get(definition["dimension"])
            if canonical and definition["unit"] != canonical:
                raise LibraryError(422, f"input {key} is in {definition['unit']}, but the estimate reads {definition['dimension']} in {canonical}: state it in {canonical}")

    except ValueError as exc:
        raise LibraryError(422, "assembly parameters need valid names and finite non-negative values") from exc
    rows = raw.get("components") or []
    if not isinstance(rows, list) or len(rows) > 100:
        raise LibraryError(422, "an assembly has at most 100 components")
    book = costbook.load()
    components = []
    bases = {"area_sf", "perimeter_lf", "wall_sf", "count", "volume_cy", "manual", "formula", "joint_lf",
             "seam_lf", "band_lf", "steps", "nosing_lf", "stair_sf", "landing_sf", "stringer_lf"}
    for index, row in enumerate(rows):
        if not isinstance(row, dict):
            raise LibraryError(422, "assembly components must be objects")
        ref = str(row.get("cost_item_ref") or "")
        item = book["items"].get(ref) or book["equipment"].get(ref)
        productivity = str(row.get("productivity_ref") or "")
        if ref and item is None:
            raise LibraryError(422, f"component {index + 1}: cost item does not exist")
        if productivity and productivity not in book["productivity"]:
            raise LibraryError(422, f"component {index + 1}: productivity does not exist")
        category = str(row.get("cost_category") or (item or {}).get("category") or
                       ("equipment" if ref in book["equipment"] else ""))
        if category and category not in costbook.CATEGORIES:
            raise LibraryError(422, "unknown component cost category")
        role = str(row.get("role") or ("labor" if productivity or category == "labor" else category or "finish"))
        if productivity and role != "labor":
            raise LibraryError(422, "productivity belongs to labor components")
        values = {**row, "item": str(row.get("item") or (item or {}).get("name") or "").strip()[:200],
                  "unit": norm_unit(str(row.get("unit") or (item or {}).get("unit") or ""))[:20],
                  "role": role[:40], "cost_category": category, "cost_item_ref": ref, "productivity_ref": productivity}
        if not values["item"] or not values["unit"]:
            raise LibraryError(422, "each component needs a name and unit")
        try:
            component = BuildupComponent.model_validate(values)
        except ValueError as exc:
            raise LibraryError(422, f"component {index + 1}: invalid quantity fields") from exc
        if component.basis not in bases:
            raise LibraryError(422, "unknown component measure basis")
        if not math.isfinite(component.waste_pct) or not 0 <= component.waste_pct <= 1:
            raise LibraryError(422, "component waste must be a finite fraction between 0 and 1")
        if component.coverage is not None and (not math.isfinite(component.coverage) or component.coverage <= 0):
            raise LibraryError(422, "component coverage must be finite and positive")
        if component.manual_qty is not None and (not math.isfinite(component.manual_qty) or component.manual_qty < 0):
            raise LibraryError(422, "component manual quantity must be finite and non-negative")
        for name in ("hours", "seam_factor"):
            value = getattr(component, name)
            if value is not None and (not math.isfinite(value) or value < 0):
                raise LibraryError(422, f"component {name} must be finite and non-negative")
        if component.basis == "formula":
            try:
                from formulas import measure_dimensions
                dimensions = measure_dimensions(measured)
                dimensions.update({key: value["dimension"] for key, value in definitions.items()})
                evaluate(component.qty_formula, {name: 1 for name in (bases - {"manual", "formula"}) | set(FORMULA_NAMES) | set(params) | set(definitions)}, strict=True,
                    dimensions=dimensions if definitions or measured.parameter_metadata or component.formula_dimension else None,
                    expected_dimension=component.formula_dimension or (
                        UNITS[component.formula_unit] if component.formula_unit else None))
            except FormulaError as exc:
                raise LibraryError(422, str(exc)) from exc
        component.key = ""   # each applied condition mints its own row identities
        component.formula_inputs = []
        component.basis_qty = None
        component.basis_from = ""
        components.append(component.model_dump(exclude_none=True))
    return {"trade": trade, "measure_kind": kind, "params": params, "components": components,
        **({"parameter_metadata": {key: value.model_dump(mode="json") for key, value in measured.parameter_metadata.items()}} if measured.parameter_metadata else {}),
        **({"parameter_definitions": definitions} if definitions else {}),
        **({"starter_ref": str(raw["starter_ref"])[:100], "starter_version": str(raw.get("starter_version", ""))[:40]} if raw.get("starter_ref") else {})}


def _clean_description(value) -> str:
    # Descriptions carry scope qualifiers; the 80-character name cleaner used
    # to silently remove their endings before the agent could ever read them.
    text=re.sub(r"[\x00-\x1f\x7f]", "", re.sub(r"\s+", " ", str(value or ""))).strip()
    if len(text)>200:
        raise LibraryError(422,"Template description exceeds 200 characters; shorten it explicitly before saving")
    return text


def _normalize_template(kind: str, raw: dict) -> dict:
    import library_render
    if not isinstance(raw, dict):
        raise LibraryError(422, "template must be an object")
    out: dict[str, Any] = {"name": _clean_name(raw.get("name"), "Untitled template"),
                           "description": _clean_description(raw.get("description"))}
    if kind == "assembly":
        out.update(_normalize_assembly(raw))
    elif kind == "estimate":
        sections = []
        for s in (raw.get("sections") or [])[:20]:
            if not isinstance(s, dict):
                continue
            nm = _clean_name(s.get("name"), "")
            if not nm:
                continue
            roles = [r for r in (s.get("roles") or []) if r in ROLE_NAMES]
            sections.append({"name": nm, "roles": list(dict.fromkeys(roles))})
        items = []
        for i, it in enumerate((raw.get("items") or [])[:100]):
            if not isinstance(it, dict):
                continue
            nm = _clean_name(it.get("name"), "")
            if not nm:
                continue
            formula = str(it.get("qty_formula") or "").strip()[:200]
            if formula:
                check_formula(formula)          # 422 now rather than at apply time
            unit = str(it.get("unit") or "ls").strip().lower()
            items.append({
                "name": nm, "section": _clean_name(it.get("section"), ""),
                "unit": unit if unit in UNITS else "ls",
                "qty": _num(it.get("qty"), 0, 1e7, f"line {i + 1} quantity"),
                "qty_formula": formula,
                "unit_cost": _num(it.get("unit_cost"), 0, 1e8, f"line {i + 1} unit cost"),
                "cost_section": it.get("cost_section") if it.get("cost_section") in
                                ("labor", "material", "equipment", "subcontract", "other") else "labor",
                "note": _clean_name(it.get("note"), "")[:200],
            })
        mk = raw.get("markups") or {}
        markups = {}
        for k, dv in DEFAULT_MARKUPS.items():
            hi = 95.0 if "margin" in k else 100.0
            v = _num(mk.get(k), 0, hi, k.replace("_pct", "").replace("_", " ") + " %")
            if v is not None:
                markups[k] = v
        try:
            rt = int(float((raw.get("rounding") or {}).get("round_to") or 0))
        except (TypeError, ValueError):
            rt = 0
        out.update(sections=sections, items=items, markups=markups,
                   rounding=({"round_to": rt if rt in ROUND_TO else 0}
                             if "round_to" in (raw.get("rounding") or {}) else {}))
    else:
        body = str(raw.get("body") or "")
        if len(body) > MAX_TEMPLATE_CHARS:
            raise LibraryError(413, f"templates are limited to {MAX_TEMPLATE_CHARS:,} characters")
        bad = library_render.unknown_fields(body, kind)
        if bad:
            raise LibraryError(422, "unknown merge field" + ("s" if len(bad) > 1 else "") + ": "
                               + ", ".join("{{" + b + "}}" for b in bad[:6]))
        out["body"] = body
        if kind == "proposal":
            out["doc_title"] = _clean_name(raw.get("doc_title"), "Bid Proposal")[:60]
            # The section builder (audit #74): a layout in "builder" mode renders from sections and a detail level;
            # "advanced" (or no layout: every template saved before the builder) renders the raw body above.
            if isinstance(raw.get("layout"), dict):
                import proposal_export
                out["layout"] = proposal_export.clean_layout(raw["layout"])
        if kind == "rfi":
            numbering = str(raw.get("numbering") or "RFI-{{n:03}}").strip()[:40]
            if "{{n" not in numbering:
                raise LibraryError(422, "the RFI number format needs {{n}} (or {{n:03}} for 001, 002…)")
            bad = library_render.unknown_fields(numbering, "rfi_number")
            if bad:
                raise LibraryError(422, "the RFI number format can only use {{n}}, {{project_number}} and {{year}}")
            subject = str(raw.get("subject") or "").strip()[:200] or "{{rfi_number}} — {{project_name}}"
            bad = library_render.unknown_fields(subject, "rfi")
            if bad:
                raise LibraryError(422, "unknown merge field in the subject: {{" + bad[0] + "}}")
            dist = [_clean_name(x, "")[:120] for x in (raw.get("distribution") or [])[:20]]
            out.update(numbering=numbering, subject=subject, distribution=[d for d in dist if d])
    return out


def save_template(kind: str, raw: dict, item_id: str | None = None, by: str = "", *, creation_id: str | None = None) -> dict:
    if kind not in KINDS:
        raise LibraryError(404, "unknown template kind")
    if item_id is not None:
        item_id = check_id(item_id, allow_builtin=False)
    clean = _normalize_template(kind, raw)
    with _LOCK:
        allt = _templates()
        rows = list(allt.get(kind, []))
        if item_id is None:
            if creation_id is not None:
                creation_id = check_id(creation_id, allow_builtin=False)
                existing = next((r for r in rows if r.get('id') == creation_id), None)
                if existing:
                    if existing.get('created_by') != by or any(existing.get(k) != v for k, v in clean.items()):
                        raise LibraryError(409, 'This draft was already saved with different values; reload the saved assembly')
                    return get_template(kind, creation_id)
            limit = MAX_ASSEMBLIES if kind == "assembly" else MAX_TEMPLATES_PER_KIND
            if len(rows) >= limit:
                raise LibraryError(409, f"the library holds up to {limit} {kind} templates")
            row = {"id": creation_id or _new_id(), "kind": kind, "created_by": by, "created_at": _now(), **clean}
            if kind == "assembly":
                row["revision"] = 1
            rows.append(row)
        else:
            row = next((r for r in rows if r.get("id") == item_id), None)
            if row is None:
                raise LibraryError(404, "template not found")
            # an assembly's version moves when what it prices changes: the conditions applied at an older one read as
            # "assembly changed" and the Library offers to update them (assembly_uses.py)
            if kind == "assembly" and any(row.get(k) != v for k, v in clean.items()):
                row["revision"] = int(row.get("revision") or 1) + 1
            row.update(clean)
        row["updated_by"], row["updated_at"] = by, _now()
        allt[kind] = rows
        _write_json(root() / "templates.json", allt)
    return get_template(kind, row["id"])


def delete_template(kind: str, item_id: str) -> None:
    if kind not in KINDS:
        raise LibraryError(404, "unknown template kind")
    item_id = check_id(item_id, allow_builtin=False)
    with _LOCK:
        allt = _templates()
        rows = [r for r in allt.get(kind, []) if r.get("id") != item_id]
        if len(rows) == len(allt.get(kind, [])):
            raise LibraryError(404, "template not found")
        allt[kind] = rows
        _write_json(root() / "templates.json", allt)
        d = _defaults()
        if d.get(kind) == item_id:
            d[kind] = BUILTIN
            _write_json(root() / "defaults.json", d)


# ── estimate templates: quantity formulas + apply ────────────────────────────
# A default line's quantity may be a formula over the takeoff — "ceil(area_sf / 2500)"
# days of supervision. Evaluated by walking a whitelisted AST: numbers, + - * / // % **,
# parentheses, the measure names below and five functions. Nothing else parses.

def eval_formula(expr: str, env: dict, *, strict: bool = False) -> float:
    """Backward-compatible company-library error boundary for shared formulas."""
    try:
        return _eval_formula(expr, env, strict=strict)
    except FormulaError as exc:
        raise LibraryError(422, str(exc)) from exc


def check_formula(expr: str) -> None:
    eval_formula(expr, {k: 1.0 for k in FORMULA_NAMES})


_TAKEOFF_FIELDS = ("area_sf", "perimeter_lf", "wall_sf", "count", "volume_cy")


def formula_inputs(model, *, live: bool = False) -> tuple[dict, dict]:
    """Formula names summed over the base-bid scope, plus review notes per name.

    Excluded and alternate-only scope is not in the base bid, so it never feeds a
    base add-on. A measure whose saved quantity metadata no longer matches its value
    (stale) withholds that name rather than summing an old number.

    ``live=True`` is the priced estimate: an input nothing measures is withheld
    ("not measured", never a zero), and a sum spanning several trades (floor area
    plus wall paint area) is withheld too — the add-on falls back to its saved
    quantity with that reason. The template preview (``live=False``) keeps its
    established evaluate-at-zero check before a takeoff exists and still computes a
    mixed-trade sum, reporting it in the notes for review.
    """
    from measurement_metadata import current_quantity
    sums, trades, notes, stale = {}, {}, {}, set()
    tags = set()
    for si in getattr(model, "scope_items", []) or []:
        if getattr(si, "excluded", False) or getattr(si, "alternate_only", False):
            continue
        m = getattr(si, "measure", None)
        if m is None:
            continue
        for name in _TAKEOFF_FIELDS:
            value = getattr(m, name, None)
            if value is None:
                continue
            if not current_quantity(m, name):
                stale.add(name)
                continue
            sums[name] = sums.get(name, 0.0) + float(value)
            trades.setdefault(name, set()).add(getattr(si, "trade", "") or "flooring")
        if (getattr(si, "finish_tag", "") or "").strip():
            tags.add(si.finish_tag)
    env = {}
    for name in _TAKEOFF_FIELDS:
        if name in stale:
            notes[name] = "stale"
            continue
        if len(trades.get(name, ())) > 1:
            notes[name] = "mixed trades (" + ", ".join(sorted(trades[name])) + ")"
            if live:
                continue
        if name in sums:
            env[name] = sums[name]
        elif live:
            notes[name] = "not measured"
        else:
            env[name] = 0.0
    # Formula inputs retain precision: rounding 9.01 SF to 1.00 SY before ceil
    # underorders a whole unit. Presentation rounding belongs in the view.
    if "area_sf" in env:
        env["area_sy"] = env["area_sf"] / 9.0
    if "area_sf" in notes:
        notes["area_sy"] = notes["area_sf"]
    env.update(rooms=len(getattr(model, "rooms", []) or []), conditions=len(tags))
    return env, notes


def takeoff_measures(model) -> dict:
    """The names a quantity formula can use, summed over the base-bid scope."""
    return formula_inputs(model)[0]


def formula_input_issue(expr: str, notes: dict) -> str:
    """Name the first noted input a formula uses, for its review message."""
    import ast
    try:
        used = {node.id for node in ast.walk(ast.parse(str(expr), mode="eval")) if isinstance(node, ast.Name)}
    except (SyntaxError, ValueError):
        return ""
    name = next((n for n in FORMULA_NAMES if n in used and n in notes), None)
    return f"{name} is {notes[name]}" if name else ""


_MARKUP_LABELS = {"labor_margin_pct": "Labor margin", "material_margin_pct": "Material margin",
                  "overhead_pct": "Overhead", "contingency_pct": "Contingency", "bond_pct": "Bond",
                  "tax_rate_pct": "Sales tax", "freight_rate_pct": "Materials handling", "profit_pct": "Profit"}


def estimate_plan(model, template: dict) -> dict:
    """What applying ``template`` would change — computed, nothing written.

    Non-destructive by construction: markups and rounding are SET (that is what a
    template is for, and each change is listed with its before/after); default lines
    are ADDED as add-ons only when the estimate has no add-on of that name already —
    an estimator's typed line is never overwritten or removed."""
    env, notes = formula_inputs(model)
    changes = []
    for k, label in _MARKUP_LABELS.items():
        if k not in (template.get("markups") or {}):
            continue
        want = float(template["markups"][k])
        have = float(getattr(model, k, 0.0) or 0.0)
        if abs(want - have) > 1e-9:
            changes.append({"field": k, "label": label, "from": have, "to": want})
    rt = float((template.get("rounding") or {}).get("round_to") or 0)
    have_rt = float(getattr(model, "round_to", 0.0) or 0.0)
    if "round_to" in (template.get("rounding") or {}) and abs(rt - have_rt) > 1e-9:
        changes.append({"field": "round_to", "label": "Round bid total up to", "from": have_rt, "to": rt})
    existing = {(getattr(a, "name", "") or "").strip().lower() for a in (getattr(model, "addons", None) or [])}
    add, keep, errors, warnings = [], [], [], []
    for it in template.get("items") or []:
        qty = it.get("qty")
        if it.get("qty_formula"):
            reason = formula_input_issue(it["qty_formula"], notes)
            try:
                qty = eval_formula(it["qty_formula"], env, strict=True)
                if reason:
                    warnings.append(f"{it['name']}: {reason}; review the calculated quantity")
            except LibraryError as e:
                errors.append(f"{it['name']}: {e.message}" + (f" ({reason})" if reason else ""))
                qty = None
        row = {"name": it["name"], "section": it.get("section") or "", "unit": it.get("unit") or "ls",
               "qty": qty, "qty_formula": it.get("qty_formula") or "", "unit_cost": it.get("unit_cost"),
               "cost_section": it.get("cost_section") or "labor", "note": it.get("note") or ""}
        (keep if it["name"].strip().lower() in existing else add).append(row)
    return {"template": {"id": template.get("id"), "name": template.get("name")},
            "markups": changes, "add": add, "keep": keep, "errors": errors, "warnings": warnings, "measures": env,
            "sections": template.get("sections") or []}


def estimate_decisions(plan: dict) -> list[dict]:
    """The decision-log records that carry out a plan — the same records the Estimate
    tab writes by hand, so a reparse replays a template exactly like typed edits."""
    recs = []
    margin = {c["field"]: c["to"] for c in plan["markups"] if c["field"] != "profit_pct"}
    if margin:
        recs.append({"target": "margin", "id": None, "fields": margin})
    profit = [c["to"] for c in plan["markups"] if c["field"] == "profit_pct"]
    if profit:   # profit is a markup-stack rate (estimating_edits RATES), not one of the legacy margin dials
        recs.append({"target": "markup", "id": None, "fields": {"profit_pct": profit[0]}})
    for row in plan["add"]:
        note = row["note"]
        if row["qty_formula"]:
            note = (note + " · " if note else "") + f"qty = {row['qty_formula']}"
        recs.append({"target": "addon_add", "id": "TPL-" + uuid.uuid4().hex[:8], "fields": {
            "name": row["name"], "qty": row["qty"], "unit": row["unit"], "unit_cost": row["unit_cost"],
            "section": row["cost_section"], "qty_formula": row["qty_formula"], "note": note[:200]}})
    return recs


# ── letterhead ────────────────────────────────────────────────────────────────
# One logo per company: the one an admin sets in Settings → Company (settings.company_logo,
# an image data: URL validated there). Proposals and RFIs print it in their letterhead
# block as an <img>, where an SVG cannot run script.

def letterhead_data_uri() -> str:
    import settings as settings_mod
    logo = str(settings_mod.get_settings().get("company_logo") or "")
    return logo if logo.startswith(getattr(settings_mod, "_LOGO_PREFIXES", ("data:image/",))) else ""


# ── per-project choice ────────────────────────────────────────────────────────

CHOICE_KINDS = ("bidsheet", "estimate", "proposal", "rfi")  # assemblies are applied per condition


def project_choice(record: dict | None) -> dict:
    """{kind: id} the project uses — its own pick when that item still exists, else the
    library default. ``picked`` says which kinds the project chose explicitly."""
    saved = (record or {}).get("library") or {}
    out, picked = {}, {}
    for kind in CHOICE_KINDS:
        want = saved.get(kind)
        ok = False
        if want:
            try:
                if kind == "bidsheet":
                    get_bidsheet(want)
                else:
                    get_template(kind, want)
                ok = True
            except LibraryError:
                ok = False
        out[kind] = want if ok else default_id(kind)
        picked[kind] = bool(ok)
    return {"choice": out, "picked": picked}


def validate_choice(fields: dict) -> dict:
    clean = {}
    for kind, v in (fields or {}).items():
        if kind not in CHOICE_KINDS:
            raise LibraryError(422, f"unknown library kind: {kind}")
        if v in (None, ""):
            clean[kind] = ""          # back to the library default
            continue
        v = check_id(str(v))
        if kind == "bidsheet":
            meta = get_bidsheet(v)
            if not meta["mapped"]:
                raise LibraryError(409, "that bid sheet isn't mapped yet — map it in the Library first")
        else:
            get_template(kind, v)
        clean[kind] = v
    return clean


# Template exchange intentionally transports the supported Library format, not
# arbitrary spreadsheet formulas or embedded code. IDs/defaults never cross tenants.
TEMPLATE_FILE_SCHEMA = "opentakeoff.company-template.v1"
MAX_TEMPLATE_FILE_BYTES = 1024 * 1024


def template_file(kind: str, item_id: str) -> dict:
    row = get_template(kind, item_id)
    clean = _normalize_template(kind, row)
    return {"schema": TEMPLATE_FILE_SCHEMA, "kind": kind, "template": clean}


def read_template_file(kind: str, data: bytes) -> dict:
    if kind not in KINDS:
        raise LibraryError(422, "unsupported template kind")
    if len(data) > MAX_TEMPLATE_FILE_BYTES:
        raise LibraryError(413, "template files are limited to 1 MB")
    try:
        def invalid_constant(value):
            raise ValueError("non-finite value")
        packet = json.loads(data.decode("utf-8-sig"), parse_constant=invalid_constant)
        if not isinstance(packet, dict) or packet.get("schema") != TEMPLATE_FILE_SCHEMA:
            raise ValueError("unsupported template format")
        if packet.get("kind") != kind:
            raise ValueError(f"choose the {packet.get('kind') or 'matching'} library section for this file")
        raw = packet.get("template")
        if not isinstance(raw, dict) or not isinstance(raw.get("name"), str) or not raw["name"].strip():
            raise ValueError("template needs a name")
        # Refuse truncated imports; authors must see the complete imported recipe.
        for key, limit in (("items", 100), ("sections", 20)):
            if key in raw and (not isinstance(raw[key], list) or len(raw[key]) > limit or any(not isinstance(x, dict) for x in raw[key])):
                raise ValueError(f"{key} must contain at most {limit} records")
        return _normalize_template(kind, raw)
    except LibraryError:
        raise
    except (ValueError, TypeError, AttributeError, KeyError, RecursionError) as exc:
        raise LibraryError(422, f"invalid template file: {exc}") from exc
