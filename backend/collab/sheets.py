"""Sheet names for words a person reads ("A121 Roof plan", "A101"), never the raw page key."""
from __future__ import annotations

import re


def sheet_name(pid: str, sheet: str) -> str:
    """The sheet as a sentence names it: its number and title ("A121 Roof plan"), else sheet_label's number or page.
    Used where a person reads about a sheet in words (the bell, Activity), never the raw page key."""
    if not sheet:
        return ""
    try:
        from project_record import api as record_api
        ident = record_api.sheet_identity(pid, sheet) or {}
    except Exception:   # noqa: BLE001 - a label only
        ident = {}
    number = " ".join(str(ident.get("number") or "").split())
    title = " ".join(str(ident.get("title") or "").split())
    if number and title:
        return f"{number} {title.capitalize() if title.isupper() else title}"
    return sheet_label(pid, sheet)


def sheet_label(pid: str, sheet: str) -> str:
    """The sheet's number for words a person reads ("A101"); the page key without .pdf when nothing better is known."""
    if not sheet:
        return ""
    try:
        from project_record import api as record_api
        ident = record_api.sheet_identity(pid, sheet)
        if ident and ident.get("number"):
            return str(ident["number"])
    except Exception:   # noqa: BLE001 - a label only
        pass
    try:
        import plan_index
        import store
        graph = plan_index.graph(store.PROJECTS_DIR / pid) or {}
        for item in graph.get("sheets") or []:
            if isinstance(item, dict) and item.get("key") in (sheet, sheet.removesuffix("#1"), sheet + "#1") and item.get("sheet_no"):
                return str(item["sheet_no"])
    except Exception:   # noqa: BLE001
        pass
    page = re.search(r"#(\d+)$", sheet)
    stem = re.sub(r"\.pdf(#\d+)?$", "", sheet, flags=re.I)
    return f"{stem} p.{page.group(1)}" if page else stem
