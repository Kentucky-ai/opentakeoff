"""Sheet names and sheet-to-sheet references for a loaded set, read from what the Plan Indexer already returned.

Nothing here reads a drawing: the sheet numbers, title blocks, printed drawing-index tables, detail callouts and page
lines all come from the stored Plan Indexer result. This only lines them up: which title goes with which number, and
which referenced sheets the loaded set has, lacks, or cannot prove either way.
"""
from __future__ import annotations

import re

_INDEX_TITLE = re.compile(r"^(?:[A-Z]+\s+)?(?:SHEET\s+INDEX|DRAWING\s+INDEX|INDEX\s+OF\s+(?:DRAWINGS|SHEETS)|"
                          r"DRAWING\s+LIST|SHEET\s+LIST|LIST\s+OF\s+(?:DRAWINGS|SHEETS))$", re.I)
_DISCIPLINE_INDEX = re.compile(r"^(?:(?:SHEET|DRAWING)\s+)?INDEX\s*[-–—:]\s*[A-Z][A-Z&/]*(?:\s+[A-Z&/]+){0,3}$", re.I)
_TITLE_COLUMN = re.compile(r"TITLE|DESCRIPTION|DRAWING NAME|SHEET NAME|^\s*NAME\s*$|COL2", re.I)
# "SEE SHEET M-108", "REFER TO DWG E-401", "SEE 3/A-501": a sheet named by a reference verb (a bare number is not)
_TEXT_REFERENCE = re.compile(r"\b(?:SEE|REFER\s+TO|REF\.?)\s+(?:(?:SHEET|SHT\.?|DWG\.?|DRAWING)\s+)?"
                             r"(?:DETAIL\s+\d{1,2}\s*/\s*|\d{1,2}\s*/\s*)?([A-Z]{1,2}-?\d{1,3}(?:\.\d+)?)\b", re.I)


def normalize_sheet_number(value) -> str:
    """M-501, M501 and m 501 are one sheet number; nothing else is folded."""
    return re.sub(r"[\s\-_]", "", str(value or "").upper())


def _table_title(table: dict) -> str:
    title = table.get("title")
    return title if isinstance(title, str) else str((title or {}).get("text") or "")


def is_drawing_index_title(text: str) -> bool:
    text = (text or "").strip()
    if len(text) < 8 or len(text) > 78:
        return False
    if _INDEX_TITLE.match(text):
        return True
    return bool(_DISCIPLINE_INDEX.match(text)) and not re.search(r"\bSCHEDULES?\b", text, re.I)


def name_sheets(graph: dict, pages: list[dict], coverage: dict | None = None) -> dict:
    coverage = coverage if coverage is not None else {"complete": True}
    indexes = [t for t in (graph or {}).get("tables") or [] if is_drawing_index_title(_table_title(t))]
    sheets = []
    for item in pages:
        key, page, title_block = item.get("key"), item.get("page") or {}, item.get("title_block")
        number = page.get("sheet_no") or None
        number_key = normalize_sheet_number(number) if number else None
        titles = []
        if isinstance(title_block, dict) and title_block.get("text") and isinstance(title_block.get("bbox"), list) \
                and len(title_block["bbox"]) == 4:
            titles.append({**title_block, "sheet": key})
        for table in indexes:
            for row in table.get("rows") or []:
                if not number_key or normalize_sheet_number(row.get("key")) != number_key:
                    continue
                for header, cell in (row.get("cells") or {}).items():
                    if _TITLE_COLUMN.search(str(header)) and (cell or {}).get("text"):
                        titles.append({"text": cell["text"], "sheet": row.get("sheet") or table.get("sheet"),
                                       "bbox": cell.get("bbox"), "source": "drawing_index"})
                        break
        distinct = list({re.sub(r"\s+", " ", t["text"].strip()).upper(): t["text"] for t in titles}.values())
        if page.get("sheet_no_bbox"):
            number_citations = [{"sheet": key, "bbox": page["sheet_no_bbox"], "source": "title_block_number"}]
        else:
            number_citations = [{"sheet": key, "bbox": list(it[1:5]), "source": "indexed_text"}
                                for it in page.get("items") or []
                                if number_key and it and normalize_sheet_number(it[0]) == number_key]
        status = ("number_unread" if not number else "title_ambiguous" if len(distinct) > 1
                  else "title_unread" if not titles else "read")
        sheets.append({"sheet": key, "number": number, "number_citations": number_citations,
                       "title": distinct[0] if len(distinct) == 1 else None, "title_citations": titles, "status": status})
    return {"sheets": sheets, "coverage": coverage}


def _placed_references(sheet: str, spans: list[dict]) -> list[dict]:
    """Reference phrases inside one text span, boxed by the phrase's share of the span's characters."""
    out = []
    for sp in spans:
        text = sp["str"]
        if not text:
            continue
        width = sp["x1"] - sp["x0"]
        for m in _TEXT_REFERENCE.finditer(text):
            at = m.start()
            out.append({"sheet": sheet, "detail": re.sub(r"\s+", " ", m.group(0)), "target_sheet": m.group(1).upper(),
                        "bbox": [sp["x0"] + at / len(text) * width, sp["y0"],
                                 sp["x0"] + (at + len(m.group(0))) / len(text) * width, sp["y1"]]})
    return out


def _references_on_page(key: str, page: dict) -> list[dict]:
    out, items = [], page.get("items") or []
    for line in page.get("lines") or []:
        if isinstance(line, (list, tuple)) and len(line) > 1 and isinstance(line[1], list) \
                and all(isinstance(part, (list, tuple)) for part in line[1]):
            # the stored line: its text plus which characters each indexed item covers (no line bbox)
            text = line[0] or ""
            for ref in _placed_references(key, [{"str": text, "x0": 0, "y0": 0, "x1": len(text), "y1": 1}]):
                boxes = [items[i][1:5] for i, start, end in line[1]
                         if end > ref["bbox"][0] and start < ref["bbox"][2] and 0 <= i < len(items)
                         and len(items[i][1:5]) == 4]
                if boxes:
                    out.append({**ref, "bbox": [min(b[0] for b in boxes), min(b[1] for b in boxes),
                                                max(b[2] for b in boxes), max(b[3] for b in boxes)]})
        elif isinstance(line, dict):
            box = line.get("bbox") or [0, 0, 0, 0]
            out += _placed_references(key, [{"str": line.get("text") or "", "x0": box[0], "y0": box[1],
                                             "x1": box[2], "y1": box[3]}])
        elif isinstance(line, (list, tuple)) and len(line) >= 5:
            out += _placed_references(key, [{"str": line[0] or "", "x0": line[1], "y0": line[2],
                                             "x1": line[3], "y1": line[4]}])
    return out


def _coverage_of(callouts: list[dict], sheets: list[dict]) -> dict:
    by_number = {normalize_sheet_number(s["sheet_number"]): s["key"] for s in sheets if s["sheet_number"]}
    unnumbered = [s["key"] for s in sheets if not s["sheet_number"]]
    groups: dict[str, dict] = {}
    for c in callouts:
        group = groups.setdefault(normalize_sheet_number(c["target_sheet"]), {"target_sheet": c["target_sheet"], "from": []})
        group["from"].append({k: c[k] for k in ("sheet", "detail") if c.get(k) is not None})
    referenced = []
    for key, g in groups.items():
        present = by_number.get(key)
        row = {"target_sheet": g["target_sheet"], "references": len(g["from"]), "from": g["from"],
               "status": "present" if present else "unverifiable" if unnumbered else "missing"}
        if present:
            row["sheet"] = present
        referenced.append(row)
    referenced.sort(key=lambda r: r["target_sheet"])
    return {"referenced": referenced, "missing": [r["target_sheet"] for r in referenced if r["status"] == "missing"],
            "unverifiable": [r["target_sheet"] for r in referenced if r["status"] == "unverifiable"],
            "unnumbered_sheets": unnumbered, "basis": "printed_callouts_and_reference_text_against_loaded_sheet_numbers"}


def _links_of(callouts: list[dict], sheets: list[dict]) -> dict:
    """A link goes only to the one sheet whose number is the callout's target; nothing is linked by guess."""
    by_number: dict[str, list[str]] = {}
    for s in sheets:
        if s["sheet_number"]:
            by_number.setdefault(normalize_sheet_number(s["sheet_number"]), []).append(s["key"])
    unnumbered = any(not s["sheet_number"] for s in sheets)
    links, unresolved = [], []
    for c in callouts:
        hits = by_number.get(normalize_sheet_number(c["target_sheet"]), [])
        if len(hits) > 1:
            unresolved.append({**c, "reason": "ambiguous"})
        elif len(hits) == 1 and hits[0] == c.get("sheet"):
            unresolved.append({**c, "reason": "own_sheet"})
        elif len(hits) == 1:
            links.append({**c, "target_key": hits[0]})
        else:
            unresolved.append({**c, "reason": "unverifiable" if unnumbered else "not_in_set"})
    return {"links": links, "unresolved": unresolved}


def sheet_references(graph: dict, pages: list[dict], coverage: dict | None = None) -> dict:
    coverage = coverage if coverage is not None else {"complete": True}
    sheets = [{"key": p.get("key"), "sheet_number": (p.get("page") or {}).get("sheet_no") or None} for p in pages]
    placed = [ref for p in pages for ref in _references_on_page(p.get("key"), p.get("page") or {})]
    callouts = [c for c in [*((graph or {}).get("callouts") or []), *placed] if c.get("target_sheet")]
    result = _coverage_of(callouts, sheets)
    links = _links_of([c for c in callouts if isinstance(c.get("bbox"), list)], sheets)
    if not coverage.get("complete", True):
        for row in result["referenced"]:
            if row["status"] == "missing":
                row["status"] = "unverifiable"
        result["unverifiable"] = list(dict.fromkeys([*result["unverifiable"], *result["missing"]]))
        result["missing"] = []
        for item in links["unresolved"]:
            if item["reason"] == "not_in_set":
                item["reason"] = "unverifiable"
    return {**result, "links": links, "coverage": coverage, "absence_claimed": False}
