"""The whole-addendum compare report and saved compares (revisions plan 2.8). Free: the user's own drawings compared on
this computer (revision_api.compare), nothing read by the Plan Indexer or Kentucky AI.

GET /api/projects/{id}/addenda/{aid}/compare-report?format=json|csv|pdf
    every sheet the addendum re-issues, compared with the sheet it replaces: the changes in words (changes outside any
    revision cloud first), the takeoffs each touches with before → after, the quantity change per condition, the
    possible new items; the addendum's new sheets listed apart. Each pair's summary is saved on the record
    (``saved_compares``), so reopening the record shows a tile per sheet without comparing again.
"""
from __future__ import annotations

import csv
import io
from datetime import datetime, timezone

from fastapi import APIRouter, Depends, HTTPException, Query, Response

import addenda
import store
from deps import require_auth

router = APIRouter()
MAX_PAIRS = 120
TILE_WORDS = 3


def _project(project_id: str) -> dict:
    if not store.is_safe_id(project_id):
        raise HTTPException(404, "project not found")
    rec = store.get_project(project_id)
    if rec is None:
        raise HTTPException(404, "project not found")
    return rec


def _record(project: dict, addendum_id: str) -> dict:
    a = next((x for x in addenda.records(project) if x.get("id") == addendum_id), None)
    if a is None:
        raise HTTPException(404, "addendum record not found")
    return a


def _rank(r: dict) -> tuple:
    # unclouded changes first (a change nobody clouded is the one an estimator misses), then by how much changed
    return (0 if r.get("outside_cloud") else 1, -int(r.get("segment_count") or 0))


def report(project_id: str, addendum_id: str) -> dict:
    import revision_api as ra
    project = _project(project_id)
    a = _record(project, addendum_id)
    pages = [p for p in a.get("pages") or [] if isinstance(p, dict) and p.get("sheet_id")]
    pairs = [(p["revises"], p["sheet_id"], p) for p in pages if p.get("status") == addenda.LINKED and p.get("revises")][:MAX_PAIRS]
    new = [p for p in pages if p.get("status") == "new"]
    unpaired = [p for p in pages if p.get("status") not in (addenda.LINKED, "new", "document", "void", "voided")]
    import main
    ann = main._read_annotations(project_id)
    cmps = ra._run_compares(project_id, [(b, i, None) for b, i, _ in pairs], len(pairs) <= ra.CARRY_TEXT_MAX_PAIRS, ann, None,
                            ledger=True) if pairs else []
    names = {}
    try:
        for (b, i, _), cmp in zip(pairs, cmps):     # each compare already named its two sheets (one read per request)
            s = cmp.get("sheets") or {}
            names[b], names[i] = (s.get("base") or {}).get("sheet_no"), (s.get("incoming") or {}).get("sheet_no")
    except Exception:   # noqa: BLE001 — sheet numbers are a supplement; the page keys stand without them
        pass
    sheets = []
    for (b, i, page), cmp in zip(pairs, cmps):
        regions = sorted([r for r in cmp.get("regions") or [] if isinstance(r, dict)], key=_rank)
        led = cmp.get("ledger") or {}
        hits = cmp.get("hits") or []
        sheets.append({
            "base": b, "incoming": i, "sheet_no": page.get("sheet_no") or names.get(i) or names.get(b),
            "method": cmp.get("method"), "warning": (cmp.get("alignment") or {}).get("warning"),
            "regions": [{"id": r.get("id"), "summary": r.get("summary") or "", "words": r.get("words") or [],
                         "outside_cloud": bool(r.get("outside_cloud")), "in_cloud": r.get("in_cloud"),
                         "bounds_norm": r.get("bounds_norm"), "shape_ids": r.get("shape_ids") or []} for r in regions],
            "issue": [x.get("summary") for x in cmp.get("sheet_issue_changes") or [] if x.get("summary")],
            "takeoffs": [{k: h.get(k) for k in ("shape_id", "condition", "label", "qty", "unit", "after", "state", "delta", "regions")}
                         for h in hits],
            "quantities": [{k: r.get(k) for k in ("condition", "unit", "before", "after", "delta", "exposure", "possible_new")}
                           for r in led.get("reconciliation") or []],
            "measured": bool(led.get("measured")),
            "possible_new": [{"condition_id": x.get("condition_id"), "n": x.get("n"), "region_id": x.get("region_id")}
                             for x in cmp.get("possible_new") or []],
            "notes": cmp.get("notes") or [],
        })
    out = {"addendum": {"id": a.get("id"), "label": a.get("label"), "kind": a.get("kind"), "number": a.get("number"),
                        "date": a.get("date")},
           "sheets": sheets,
           "new_sheets": [{"sheet_id": p["sheet_id"], "sheet_no": p.get("sheet_no")} for p in new],
           "unpaired": [{"sheet_id": p["sheet_id"], "sheet_no": p.get("sheet_no"), "status": p.get("status")} for p in unpaired],
           "generated": datetime.now(timezone.utc).isoformat()}
    out["summary"] = {"changed_sheets": sum(1 for s in sheets if s["regions"]), "compared": len(sheets),
                      "new_sheets": len(new), "changes": sum(len(s["regions"]) for s in sheets),
                      "outside_cloud": sum(1 for s in sheets for r in s["regions"] if r["outside_cloud"]),
                      "takeoffs_touched": sum(len(s["takeoffs"]) for s in sheets),
                      "possible_new": sum(int(x.get("n") or 0) for s in sheets for x in s["possible_new"])}
    _save_tiles(project_id, addendum_id, out)
    return out


def _tile(s: dict, ts: str) -> dict:
    return {"base": s["base"], "incoming": s["incoming"], "sheet_no": s.get("sheet_no"), "ts": ts,
            "changes": len(s["regions"]), "outside_cloud": sum(1 for r in s["regions"] if r["outside_cloud"]),
            "words": [r["summary"] for r in s["regions"] if r["summary"]][:TILE_WORDS],
            "takeoffs": len(s["takeoffs"]), "possible_new": sum(int(x.get("n") or 0) for x in s["possible_new"]),
            "warning": s.get("warning"),
            "quantities": [q for q in s["quantities"] if q.get("delta") not in (None, 0, 0.0)][:6]}


def _save_tiles(project_id: str, addendum_id: str, rep: dict) -> None:
    """Each pair's compare kept on the record (STACK-style persistent overlays): the record shows a tile per sheet."""
    tiles = [_tile(s, rep["generated"]) for s in rep["sheets"]]

    def fn(project: dict) -> None:
        for a in project.get("addendum_records") or []:
            if isinstance(a, dict) and a.get("id") == addendum_id:
                a["saved_compares"] = tiles
                a["saved_compares_ts"] = rep["generated"]
    try:
        store.mutate_project(project_id, fn, touch=False)
    except Exception:   # noqa: BLE001 — the report stands without its saved tiles
        import logging
        logging.getLogger("spline").warning("addendum compare report: tiles not saved", exc_info=True)


def csv_text(rep: dict) -> str:
    buf = io.StringIO()
    w = csv.writer(buf)
    a = rep["addendum"]
    w.writerow(["Addendum", a.get("label") or "", "Date", a.get("date") or ""])
    w.writerow([])
    w.writerow(["Sheet", "Earlier page", "New page", "Change", "Outside any cloud", "In cloud", "Takeoffs touched"])
    for s in rep["sheets"]:
        if not s["regions"]:
            w.writerow([s.get("sheet_no") or "", s["base"], s["incoming"], "no change found", "", "", ""])
        for r in s["regions"]:
            touched = [t for t in s["takeoffs"] if r["id"] in (t.get("regions") or [])]
            w.writerow([s.get("sheet_no") or "", s["base"], s["incoming"], r["summary"], "yes" if r["outside_cloud"] else "",
                        (r.get("in_cloud") or {}).get("rev") or "" if isinstance(r.get("in_cloud"), dict) else "",
                        "; ".join(f"{t.get('condition') or ''} {t.get('label') or ''} {t.get('qty')} {t.get('unit')}"
                                  + (f" -> {t.get('after')}" if t.get("after") is not None else "") for t in touched)])
    w.writerow([])
    w.writerow(["Sheet", "Condition", "Unit", "Before", "After", "Change", "At risk", "Possible new items"])
    for s in rep["sheets"]:
        for q in s["quantities"]:
            w.writerow([s.get("sheet_no") or s["incoming"], q.get("condition") or "", q.get("unit") or "", q.get("before"),
                        q.get("after"), q.get("delta"), q.get("exposure"), q.get("possible_new") or ""])
    if rep["new_sheets"]:
        w.writerow([])
        w.writerow(["New sheet", "Page"])
        for p in rep["new_sheets"]:
            w.writerow([p.get("sheet_no") or "", p["sheet_id"]])
    return buf.getvalue()


def pdf_bytes(rep: dict) -> bytes:
    """The report as a plain PDF (reportlab, base-14 fonts: no font file, no network)."""
    from reportlab.lib.pagesizes import letter
    from reportlab.lib.styles import getSampleStyleSheet
    from reportlab.lib.units import inch
    from reportlab.platypus import Paragraph, SimpleDocTemplate, Spacer, Table, TableStyle
    from reportlab.lib import colors
    from xml.sax.saxutils import escape
    styles = getSampleStyleSheet()
    buf = io.BytesIO()
    doc = SimpleDocTemplate(buf, pagesize=letter, leftMargin=0.6 * inch, rightMargin=0.6 * inch,
                            topMargin=0.6 * inch, bottomMargin=0.6 * inch, title=f"{rep['addendum'].get('label')} compare report")
    P = lambda t, st="BodyText": Paragraph(escape(str(t)), styles[st])  # noqa: E731
    a, sm = rep["addendum"], rep["summary"]
    story = [P(f"{a.get('label') or 'Addendum'} — what changed", "Title"),
             P(f"Dated {a.get('date') or '—'} · {sm['compared']} sheet(s) compared, {sm['changed_sheets']} changed, "
               f"{sm['new_sheets']} new · {sm['changes']} change(s), {sm['outside_cloud']} outside any cloud · "
               f"{sm['takeoffs_touched']} takeoff(s) touched" + (f" · {sm['possible_new']} possible new item(s)" if sm["possible_new"] else "")),
             Spacer(1, 8)]
    for s in rep["sheets"]:
        story.append(P(f"{s.get('sheet_no') or s['incoming']}  ({s['base']} → {s['incoming']})", "Heading2"))
        if s.get("warning"):
            story.append(P(f"Alignment: {s['warning']} — check this sheet by eye"))
        if not s["regions"]:
            story.append(P("No change found."))
        for n, r in enumerate(s["regions"], 1):
            where = "outside any cloud" if r["outside_cloud"] else ""
            story.append(P(f"{n}. {r['summary'] or 'changed linework'}" + (f" — {where}" if where and where not in (r['summary'] or '') else "")))
        for line in s["issue"][:6]:
            story.append(P(f"Title block: {line}"))
        rows = [["Condition", "Unit", "Before", "After", "Change"]] + [
            [q.get("condition") or "", q.get("unit") or "", _n(q.get("before")), _n(q.get("after")) if s["measured"] else "—",
             _n(q.get("delta")) if s["measured"] else f"at risk {_n(q.get('exposure'))}"] for q in s["quantities"]]
        if len(rows) > 1:
            t = Table(rows, hAlign="LEFT")
            t.setStyle(TableStyle([("FONT", (0, 0), (-1, 0), "Helvetica-Bold"), ("FONTSIZE", (0, 0), (-1, -1), 8),
                                   ("GRID", (0, 0), (-1, -1), 0.25, colors.grey)]))
            story += [Spacer(1, 4), t]
        if s["possible_new"]:
            story.append(P(f"Possible new items: {sum(int(x.get('n') or 0) for x in s['possible_new'])} (counted symbols the new sheet adds with no count on them)"))
        story.append(Spacer(1, 8))
    if rep["new_sheets"]:
        story.append(P("New sheets", "Heading2"))
        for p in rep["new_sheets"]:
            story.append(P(f"{p.get('sheet_no') or ''} {p['sheet_id']}"))
    doc.build(story)
    return buf.getvalue()


def _n(v) -> str:
    if v is None:
        return "—"
    try:
        f = float(v)
    except (TypeError, ValueError):
        return str(v)
    return f"{f:,.0f}" if abs(f) >= 100 else f"{f:,.2f}".rstrip("0").rstrip(".")


@router.get("/api/projects/{project_id}/addenda/{addendum_id}/compare-report")
def compare_report(project_id: str, addendum_id: str, format: str = Query("json", pattern="^(json|csv|pdf)$"),
                   _: None = Depends(require_auth)):
    rep = report(project_id, addendum_id)
    label = str(rep["addendum"].get("label") or addendum_id).replace('"', "")
    if format == "csv":
        return Response(csv_text(rep), media_type="text/csv; charset=utf-8",
                        headers={"Content-Disposition": f'attachment; filename="{label} compare report.csv"'})
    if format == "pdf":
        return Response(pdf_bytes(rep), media_type="application/pdf",
                        headers={"Content-Disposition": f'attachment; filename="{label} compare report.pdf"'})
    return rep
