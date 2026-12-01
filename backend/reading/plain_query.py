"""query_table over schedules read from the sheets' own text layer (reading/text_tables.py), for a project with no Plan
Indexer read: plain filters only. A row matches a row key, a column, a cell value or a cell text exactly as printed
(spaces and case folded); nothing is aliased, expanded or read sideways. The Plan Indexer's query-table answers an
indexed set (served_reading.query_job), with its fuller matching.

The reply has the shape the Plan Indexer's query-table returns, so the app's citations and checks read both."""
from __future__ import annotations

import re


def _fold(value, spaces: str = " ") -> str:
    return re.sub(r"\s+", spaces, str(value or "").strip().upper())


def _cited(cell, fallback_sheet) -> dict | None:
    if isinstance(cell, dict) and isinstance(cell.get("text"), str) and isinstance(cell.get("bbox"), list):
        return {"text": cell["text"], "bbox": cell["bbox"], "sheet": cell.get("sheet") or fallback_sheet}
    return None


def query(graph: dict, opts: dict) -> dict:
    title, row_key, column = opts.get("title") or "", opts.get("row_key") or "", opts.get("column") or ""
    cell_value, cell_contains = opts.get("cell_value") or "", opts.get("cell_contains") or ""
    limit, offset = int(opts.get("limit") or 100), int(opts.get("offset") or 0)
    include_cells, sheet_id = bool(opts.get("include_cells")), opts.get("sheet_id") or ""
    if not any((title, row_key, column, cell_value, cell_contains, sheet_id)):
        return {"error": "Pass at least one of title, row_key, column, cell_value, or cell_contains."}
    if not (graph or {}).get("available") and not (graph or {}).get("tables"):
        return {"error": "The sheet graph is unavailable; schedules may be unread."}
    title_needle = re.sub(r"\s+\d+\s+OF\s+\d+\s*$", "", _fold(title), flags=re.I).strip()
    row_needle, col_needle = _fold(row_key, ""), _fold(column)
    value_needle, contains_needle = _fold(cell_value), _fold(cell_contains)
    narrowed = bool(row_key or column or cell_value or cell_contains)
    found, seen = [], set()
    for table in graph.get("tables") or []:
        table_title = ((table.get("title") or {}).get("text") if isinstance(table.get("title"), dict) else table.get("title")) or ""
        if title_needle and title_needle not in _fold(table_title):
            continue
        headers = list(table.get("headers") or table.get("columns") or [])
        selected = [h for h in headers if col_needle in h.upper()] if col_needle else headers
        if col_needle and not selected:
            continue
        for row in table.get("rows") or []:
            sheet = row.get("sheet") or table.get("sheet")
            cells_in = row.get("cells") or {}
            if sheet_id and sheet != sheet_id:
                continue
            if row_needle and _fold(row.get("key"), "") != row_needle:
                continue
            texts = [_fold(c.get("text")) for c in cells_in.values() if isinstance(c, dict)]
            if value_needle and value_needle not in texts:
                continue
            if contains_needle and not any(contains_needle in t for t in texts):
                continue
            all_cells = {h: c for h in headers if (c := _cited(cells_in.get(h), sheet))}
            cells = {h: c for h in selected if (c := _cited(cells_in.get(h), sheet))}
            if col_needle and not cells:
                continue
            key = f"{_fold(table_title)}::{row.get('section') or ''}::{_fold(row.get('key'), '')}"
            if key in seen:
                continue
            seen.add(key)
            ident_header = next((h for h in headers if h in all_cells and _fold(all_cells[h]["text"], "") == _fold(row.get("key"), "")), None)
            identity = ({"header": ident_header, "text": all_cells[ident_header]["text"], "bbox": all_cells[ident_header]["bbox"]}
                        if ident_header else None)
            found.append({"sheet": sheet, "sheet_no": table.get("sheet_no"), "kind": table.get("kind"),
                          "title": {"text": table_title, "bbox": (table.get("title") or {}).get("bbox")} if table_title else None,
                          "region": table.get("region"), "headers": selected,
                          "row": {"key": row.get("key"), **({"section": row["section"]} if row.get("section") else {}),
                                  "identity": identity, "cells": cells, "all_cells": all_cells}})
    keys_only = not narrowed and len(found) > 3 and not include_cells
    page = []
    for m in found[offset:offset + limit]:
        m = {**m, "family_mark": True, "row": {**m["row"], "family_mark": True}}
        if keys_only:
            ident = m["row"]["identity"]
            mark = {ident["header"]: {"text": ident["text"], "bbox": ident["bbox"]}} if ident else {}
            m = {**{k: m[k] for k in ("sheet", "sheet_no", "kind", "title", "region", "family_mark")},
                 "headers": [ident["header"]] if ident else [],
                 "row": {"key": m["row"]["key"], "identity": ident, "family_mark": True, "cells": mark, "all_cells": mark}}
        page.append(m)
    more = offset + len(page) < len(found)
    out = {"query": {"title": title or None, "row_key": row_key or None, "column": column or None,
                     "cell_value": cell_value or None, "cell_contains": cell_contains or None},
           "count": len(found), "offset": offset, "has_more": more,
           "next_offset": offset + len(page) if more else None, "truncated": offset > 0 or more, "matches": page}
    if more:
        out["page_next_move"] = (f"More rows remain. Repeat the same filters with offset={offset + len(page)} and a small "
                                 "limit. For all cited cells request include_cells=true.")
    if not found:
        out["next_move"] = ("No matching read rows. Check coverage and inspect unread sheets before claiming absence.")
    elif keys_only:
        out["next_move"] = "This broad result lists row identities. Query a row and column for cited values."
    else:
        out["next_move"] = ("Answer using the cited cells under their returned column names. Quote codes exactly. Partial "
                            "coverage elsewhere limits absence claims, not these returned cells.")
    return out
