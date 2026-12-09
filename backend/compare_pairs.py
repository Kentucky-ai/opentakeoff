"""Is a compare pair one sheet's lineage, and which way round? (revisions plan 0.14, audit B63.)

compare_sheets / the overlay diff any two pages they are given. An agent that picks the wrong pair (bid A1.1 against
E1.1) or the right pair backwards (Addendum 1 as the base, the bid as the revision) used to get 52 "changes" or every
takeoff reported as new, with no word that the pair was wrong. ``describe`` names both sides (sheet number, issue) and
says so, from what is free: the addendum records' page lineage (addenda.lineage) and, without the Plan Indexer, the
open-source title-block reader's sheet numbers (os_reading.sheet_numbers). It never calls the Plan Indexer: with the
Plan Indexer on, only the record's own numbers are used. Read-only.
"""
from __future__ import annotations

import logging
import re

log = logging.getLogger("spline.compare_pairs")


def _norm(n) -> str:
    return re.sub(r"[\s\-_]", "", str(n or "")).upper()


def _numbers(project_id: str, record: dict, lin: dict) -> dict[str, str]:
    nums: dict[str, str] = {}
    try:
        # the light read: numbers the free reader already has, never a page walk per call
        import os_reading
        if os_reading.use(project_id):
            import sheet_identity
            nums.update({k: v for k, v in sheet_identity.numbers(project_id, record, read=False).items() if v})
    except Exception:  # noqa: BLE001 - no free read here: the record's numbers still answer
        log.debug("free sheet numbers unavailable for %s", project_id, exc_info=True)
    for a in record.get("addendum_records") or []:
        for r in (a.get("pages") or []) if isinstance(a, dict) else []:
            if isinstance(r, dict) and r.get("sheet_no") and r.get("sheet_id"):
                nums.setdefault(r["sheet_id"], r["sheet_no"])
            for c in (r.get("candidates") or []) if isinstance(r, dict) else []:
                if isinstance(c, dict) and c.get("sheet_no") and c.get("sheet_id"):
                    nums.setdefault(c["sheet_id"], c["sheet_no"])
    for sid, node in lin.items():
        if node.get("sheet_no"):
            nums.setdefault(sid, node["sheet_no"])
    return nums


def _chain(lin: dict, sid: str) -> list[str]:
    """sid, the page it revises, that page's, … (the issues before it, newest first)."""
    out, cur = [], sid
    while cur and cur not in out and len(out) < 64:
        out.append(cur)
        cur = (lin.get(cur) or {}).get("revises")
    return out


def _same(a: str, b: str) -> bool:
    return str(a).replace("#1", "") == str(b).replace("#1", "")


def numbers(project_id: str) -> dict[str, str]:
    """{sheet key: sheet number} for the project, once: a request comparing many pairs passes it to describe()."""
    import addenda
    import store
    record = store.get_project(project_id) or {}
    return _numbers(project_id, record, addenda.lineage(record))


def describe(project_id: str, base: str, incoming: str, nums: dict | None = None) -> tuple[dict, list[dict]]:
    """({base: {sheet_id, sheet_no, issue}, incoming: {…}}, [warning {code, message}]). Codes: ``reversed`` (the
    revision was given as the base), ``not_lineage`` (two different sheets, or two chains), ``unrecorded`` (the same
    sheet number on both pages, but no addendum record pairs them yet)."""
    import addenda
    import store
    record = store.get_project(project_id) or {}
    lin = addenda.lineage(record)
    up_incoming, up_base = _chain(lin, incoming), _chain(lin, base)
    right_way = any(_same(x, base) for x in up_incoming[1:])
    if nums is None:
        # the right way round along the records, both pages numbered there: no warning to word and nothing to look up,
        # so nothing is read; otherwise the light read
        own = {sid: n["sheet_no"] for sid, n in lin.items() if n.get("sheet_no")}
        has = lambda sid: own.get(sid) or own.get(sid.replace("#1", ""))  # noqa: E731
        nums = own if right_way and has(base) and has(incoming) else _numbers(project_id, record, lin)

    def side(sid: str) -> dict:
        node = lin.get(sid) or lin.get(sid.replace("#1", "")) or {}
        issue = node.get("addendum_label") if node.get("addendum_id") else ("earlier issue" if node.get("superseded_by") else None)
        return {"sheet_id": sid, "sheet_no": nums.get(sid) or nums.get(sid.replace("#1", "")) or node.get("sheet_no"),
                **({"issue": issue} if issue else {}), **({"superseded_by": node["superseded_by"]} if node.get("superseded_by") else {})}

    sheets = {"base": side(base), "incoming": side(incoming)}
    nb, ni = sheets["base"]["sheet_no"], sheets["incoming"]["sheet_no"]
    label = lambda s: f"{s['sheet_no']} ({s['sheet_id']})" if s.get("sheet_no") else s["sheet_id"]  # noqa: E731
    warnings: list[dict] = []
    if right_way:
        pass                                   # incoming re-issues base (directly or along the chain): the right way round
    elif any(_same(x, incoming) for x in up_base[1:]):
        warnings.append({"code": "reversed", "message": (
            f"the pair is reversed: {label(sheets['incoming'])} is the EARLIER issue that {label(sheets['base'])} "
            "re-issues, so added reads as removed and every takeoff as new. Swap sheet_a and sheet_b.")})
    elif nb and ni and _norm(nb) != _norm(ni):
        warnings.append({"code": "not_lineage", "message": (
            f"{label(sheets['base'])} and {label(sheets['incoming'])} are different sheets and no addendum links them: the "
            "regions are the differences between two drawings, not a revision. Compare a page with the page that "
            "re-issues it (list_sheet_revisions).")})
    elif nb and ni:
        warnings.append({"code": "unrecorded", "message": (
            f"both pages carry sheet number {nb}, but no addendum record pairs them yet: record the addendum (Addenda) "
            "and pair the page, so the change is tracked and the takeoff can be carried.")})
    elif (base in lin or incoming in lin) and _chain(lin, base)[-1] != _chain(lin, incoming)[-1]:
        warnings.append({"code": "not_lineage", "message": (
            f"{label(sheets['base'])} and {label(sheets['incoming'])} are not one sheet's issues in the addendum records.")})
    return sheets, warnings
