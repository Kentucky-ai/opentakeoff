"""The one-click scale for an unscaled sheet (the printed plan scale the sheet states), for the takeoff procedures and
the canvas. (Moved out of the previous agent, assistant.py.)"""
from __future__ import annotations

import re


def scale_offer(project_id: str, sheet: str, *, cached_only: bool = False, read_s: float = 0.0) -> dict | None:
    """The one-click scale for an unscaled sheet: its printed plan scale (plan_scale via main), with the sheet number to
    show. None when the sheet states none the reader trusts. cached_only: only a read already kept (scale_reads); a
    sheet without one has no offer (the Plan Indexer reads every sheet's scale with the set). Never a vision model: the chat turn offers what the sheet's text states, and the
    canvas's AI scale and a takeoff's own scale step (main.ensure_verified_scale) read the image when asked to.
    read_s: kept for the callers; the scales are read with the set by the Plan Indexer, never here."""
    import main
    import plan_index
    if cached_only:
        import scale_reads
        found, got = scale_reads.lookup(project_id, sheet)
        if not found:
            return None     # the Plan Indexer reads each sheet's scale with the set; nothing is read here
    else:
        got = main._plan_scale_offer(project_id, sheet)
    if not got:
        return None
    number = ""
    try:
        g = plan_index.graph(main.store.PROJECTS_DIR / project_id) or {}
        number = next((x.get("sheet_no") for x in g.get("sheets") or [] if isinstance(x, dict)
                       and x.get("key") in (sheet, sheet.removesuffix("#1"), sheet + "#1") and x.get("sheet_no")), "") or ""
    except Exception:  # noqa: BLE001 - the number is a label only
        number = ""
    return {"sheet_id": sheet, "sheet": number or re.sub(r"\.pdf(#|$)", r"\1", sheet, flags=re.I),
            "label": got["label"], "why": got["why"], "source": got["source"],
            "verified": bool(got.get("verified")), "printed": bool(got.get("printed")), "ai": bool(got.get("ai")),
            "dims": got.get("dims")}
