"""Composite answers from the project record: one call per question the agent used to answer with a chain of reads.

    lookup_mark(mark)   everything about a code or mark: its rows in every schedule, its legend entry, its specification
                        section and products, the rooms and sheets that use it, the conditions and quantities on it
    room_facts(room)    a room's finishes, printed vs measured area, doors, ceiling, sheets and notes
    door_facts(door)    a door's schedule row, type, frame, hardware set and the specification section that defines it
    project_status()    the readiness checklist (main's /readiness) beside the record's review counts and coverage
    get_record / search_record / project_review   the record's own one-hop view, search and review list

Every answer is {status: ok | partial | not_in_record, ..., sources[]}. "not_in_record" says what was searched and
offers one bounded source read (`next_read`), so the agent can say "not in the record" and, if the person wants,
look once. Nothing here reads a drawing: the record is the single source, and the agent recites it.
"""
from __future__ import annotations

import re
from collections import Counter, defaultdict
from pathlib import Path

from . import api, proposals, resolve, storage
from .inventory import number_of, resolved_of
from .schema import canonical, printed

MAX_ITEMS = 24


def _dir(project_id: str, project_dir: Path | None) -> Path:
    return api._dir(project_id, project_dir)


def _record(project_id: str, project_dir: Path | None = None) -> dict:
    # before the Plan Indexer builds the record every answer is "not in the record", record_state "not_built"
    return storage.ensure_or_empty(_dir(project_id, project_dir))


class _View:
    """The record with in/out link lists, for one answer."""

    def __init__(self, record: dict):
        self.r = record
        self.E = record.get("entities") or {}
        self.out, self.inc = defaultdict(list), defaultdict(list)
        for lk in (record.get("links") or {}).values():
            self.out[lk["from"]].append(lk)
            self.inc[lk["to"]].append(lk)
        # every sheet by its resolved number (inventory.identity: printed, else the drawing index's for a page whose
        # number was not read), else its page id
        self.number = {k[6:]: (number_of(e["facts"]) or k[6:]) for k, e in self.E.items() if e["kind"] == "sheet"}

    def outs(self, eid, rel=None, kind=None):
        return [lk for lk in self.out.get(eid, []) if (rel is None or lk["rel"] == rel)
                and (kind is None or self.E.get(lk["to"], {}).get("kind") == kind)]

    def ins(self, eid, rel=None, kind=None):
        return [lk for lk in self.inc.get(eid, []) if (rel is None or lk["rel"] == rel)
                and (kind is None or self.E.get(lk["from"], {}).get("kind") == kind)]

    def src(self, s: dict | None, text: bool = True) -> dict | None:
        if not s:
            return None
        sheet = s.get("sheet_id") or ""
        out = {"sheet": self.number.get(sheet, sheet), "sheet_id": sheet,
               "bbox_norm": [round(x, 4) for x in s["bbox_norm"]] if s.get("bbox_norm") else None}
        if text and s.get("text"):
            out["text"] = str(s["text"])[:160]
        return out

    def conflicts(self, eid):
        return [{"field": c["field"], "values": [{"value": v.get("value"), "source": self.src(v.get("source"))}
                                                 for v in c.get("values") or []][:4]}
                for c in self.r.get("conflicts") or [] if c["about"] == eid and c.get("status") == "open"]

    def unresolved(self, eid):
        return [{"kind": u["kind"], "why": u["why"], "suggested_action": u.get("suggested_action") or "",
                 "candidates": [self.label(x) for x in u.get("candidates") or []][:5]}
                for u in self.r.get("unresolved") or [] if u["entity_id"] == eid]

    def label(self, eid):
        return (self.E.get(eid) or {}).get("label") or eid

    def sheets(self, eid):
        seen = []
        for lk in self.outs(eid, "shown_on"):
            n = self.number.get(lk["to"][6:], lk["to"][6:])
            if n not in seen:
                seen.append(n)
        return seen[:40]


def _method_word(lk) -> str:
    if "measured outline" in str((lk.get("source") or {}).get("text") or ""):
        return "inside the room's measured outline on the plan"
    if " drawn inside room " in str((lk.get("source") or {}).get("text") or ""):
        return "its tag is drawn inside the room's walls on the plan"
    return {"printed_reference": "printed reference", "exact_key": "exact key", "normalized_key": "same key, other spelling",
            "same_sheet_position": "printed in the room's tag stack on the plan", "near_key": "one letter off (unconfirmed)",
            "person": "confirmed by a person", "takeoff": "takeoff",
            "legend_match": "the room's hatch on the finish plan matches the legend swatch",
            "room_region": "printed inside the room's area on the plan",
            "leader": "a finish plan callout whose leader line points into the room"}.get(lk["method"], lk["method"])


def _row_view(v: _View, row_id: str) -> dict:
    row = v.E.get(row_id) or {}
    f = row.get("facts") or {}
    sched = v.E.get(f.get("schedule") or "") or {}
    cells = {k: val for k, val in (f.get("cells") or {}).items() if str(val or "").strip()}
    out = {"schedule": f.get("table_title") or sched.get("label"), "schedule_kind": (sched.get("facts") or {}).get("kind"),
           "sheet": v.number.get(f.get("sheet") or "", f.get("sheet")), "row": f.get("key"), "cells": cells,
           "source": v.src((row.get("sources") or [None])[0])}
    keyed = [v.E[lk["to"]] for lk in v.outs(row_id, "keyed_to") if v.E.get(lk["to"], {}).get("kind") == "note"]
    if keyed:
        # the schedule notes the row's NOTES / REMARKS cell names, with their text
        out["notes_keyed"] = [{"note": n["facts"].get("number") or n["key"], "text": n["facts"].get("text")} for n in keyed]
    if f.get("uncertain_cells"):
        out["uncertain_cells"] = f["uncertain_cells"]
    if f.get("unreadable_cells"):
        out["unreadable_cells"] = f["unreadable_cells"]
    if f.get("cells_printed"):
        out["corrected_cells"] = {k: {"printed": f["cells_printed"][k], "now": cells.get(k)} for k in f["cells_printed"]}
    if f.get("excluded"):
        out["excluded"] = f["excluded"]
    terms = abbreviations_used(v, row_id, " ".join(str(x) for x in cells.values()))
    if terms:
        out["abbreviations"] = terms
    return out


def abbreviations_used(v: _View, eid: str, text: str = "") -> list[dict]:
    """The abbreviations an entity's printed text uses, each with what the set's abbreviation list prints for it and
    where; a standard term the set's lists do not print (or a set printing no list) gets the standard meaning of the
    small table, labelled as standard. A printed meaning always wins."""
    out = []
    for lk in v.outs(eid, "abbreviation"):
        ab = v.E.get(lk["to"]) or {}
        f = ab.get("facts") or {}
        defs = f.get("definitions") or []
        item = {"term": f.get("abbr"), "expansion": f.get("expansion"), "printed": True,
                "sheet": (defs[0] if defs else {}).get("sheet_number") or "", "source": v.src((ab.get("sources") or [None])[0])}
        if f.get("expansions_differ"):
            item["other_expansions"] = [f"{d['expansion']} ({d.get('sheet_number') or d['sheet']})" for d in defs[1:4]
                                        if canonical(d["expansion"]) != canonical(f.get("expansion"))]
        out.append(item)
    if not text:
        return out[:8]
    if "_printed_abbr" not in v.__dict__:
        v._printed_abbr = {canonical((e.get("facts") or {}).get("abbr")) for e in _kind(v, "abbreviation")}
    from .abbreviations import STANDARD, terms_in
    note = ("standard meaning; not printed in this set's abbreviation list" if v._printed_abbr
            else "standard construction usage; this set prints no abbreviation list")
    have = {canonical(x["term"]) for x in out}
    out += [{"term": t, "expansion": STANDARD[t], "printed": False, "note": note} for t in terms_in(text, STANDARD)
            if canonical(t) not in have and canonical(t) not in v._printed_abbr]
    return out[:8]


def mark_mismatches(v: _View, eids) -> list[dict]:
    """The cross-discipline mark items (derive._mark_families) on these codes: the mark, what the other discipline's
    schedule calls the item, and the sources."""
    want = set(eids)
    out = []
    for u in v.r.get("unresolved") or []:
        if u.get("kind") == "mark_mismatch" and u.get("entity_id") in want:
            out.append({"about": v.label(u["entity_id"]), "why": u["why"], "candidates": [v.label(x) for x in u.get("candidates") or []],
                        "suggested_action": u.get("suggested_action") or "",
                        "sources": [s for s in (v.src(x) for x in u.get("sources") or []) if s]})
    return out[:12]


def _legend_view(v: _View, lid: str) -> dict:
    lg = v.E.get(lid) or {}
    f = lg.get("facts") or {}
    sid = (lg.get("sheet_ids") or [""])[0]
    out = {"legend": f.get("legend_title") or lg.get("label"), "kind": f.get("kind"), "code": f.get("code"),
           "description": str(f.get("description") or "")[:300], "sheet": v.number.get(sid, ""),
           "source": v.src((lg.get("sources") or [None])[0])}
    de = _legend_drawn(v, lid)
    if de is not None and sid and sheet_views(v, sid):
        # the legend's sheet prints titled views: the views the entry's tags are drawn in on that sheet
        dv = drawn_views(de, sid)
        out["drawn_in_views"] = view_words(dv) or [f"no tag of it is drawn on {out['sheet'] or 'this sheet'}"]
    return out


def _legend_drawn(v: _View, lid: str) -> dict | None:
    """The entity whose drawn tags a legend entry's code is: the legend's own, else the code it defines."""
    lg = v.E.get(lid) or {}
    if (lg.get("facts") or {}).get("drawn_in_views") or (lg.get("facts") or {}).get("drawn_outside_views"):
        return lg
    for lk in v.ins(lid, "defined_by"):
        e = v.E.get(lk["from"])
        if e and e["kind"] == "code" and lk["method"] != "near_key":
            return e
    return None


def legend_view_split(v: _View, lids: list[str], entries: list[dict], query: str) -> dict:
    """Legend entries split by the titled view a question names on their sheets: {kept, not_drawn [{code, legend,
    sheet, drawn_in}], asked [view]}; nothing split (every entry kept) when it names no view of their sheets."""
    sids = list(dict.fromkeys((v.E.get(lid) or {}).get("sheet_ids", [""])[0] for lid in lids))
    asked = views_named(v, query, [s for s in sids if s])
    if not asked:
        return {"kept": entries, "not_drawn": [], "asked": []}
    kept, gone = [], []
    for lid, x in zip(lids, entries):
        sid = (v.E.get(lid) or {}).get("sheet_ids", [""])[0]
        de = _legend_drawn(v, lid)
        if not any(a["sheet_id"] == sid for a in asked) or de is None or view_fit(de, sid, asked) != "not":
            kept.append(x)
        else:
            gone.append({"code": x.get("code"), "legend": x.get("legend"), "sheet": x.get("sheet"),
                         "drawn_in": x.get("drawn_in_views") or []})
    return {"kept": kept, "not_drawn": gone, "asked": [a["view"] for a in asked]}


# ── the titled view a tag is drawn in (record facts.drawn_in_views, details.tags_to_views; 2026-10-28, c13.9) ──
# A sheet's legend (a keynote legend shared by a first and a second floor plan) is not the view's: a keynote applies
# to a view only where its tag is drawn inside that view. A question naming a view, floor or level keeps the entries
# drawn in it and says which legend rows are not drawn there.

NOT_IN_VIEW = "not inside a titled view"
_ORDINAL = {"1": "FIRST", "2": "SECOND", "3": "THIRD", "4": "FOURTH", "5": "FIFTH", "6": "SIXTH", "7": "SEVENTH",
            "8": "EIGHTH", "9": "NINTH", "10": "TENTH", "ONE": "FIRST", "TWO": "SECOND", "THREE": "THIRD", "FOUR": "FOURTH",
            "FIVE": "FIFTH", "SIX": "SIXTH"}
_LEVEL_WORD = r"(FIRST|SECOND|THIRD|FOURTH|FIFTH|SIXTH|SEVENTH|EIGHTH|NINTH|TENTH|GROUND|LOWER|UPPER|MAIN|TOP|BASEMENT)"
_LEVEL_RX = (re.compile(rf"\b{_LEVEL_WORD}\s+(?:FLOOR|LEVEL|STOR(?:Y|EY))\b"),
             re.compile(r"\b(\d{1,2})(?:ST|ND|RD|TH)\s+(?:FLOOR|LEVEL|STOR(?:Y|EY))\b"),
             re.compile(r"\b(?:LEVEL|FLOOR|LVL)\s*(\d{1,2}|ONE|TWO|THREE|FOUR|FIVE|SIX)\b"),
             re.compile(r"\b(?:ROOF|MEZZANINE|PENTHOUSE|BASEMENT|CELLAR)(?=\s+(?:PLAN|LEVEL|FLOOR)\b)"))
_LEVEL_SHORT = re.compile(r"\bL(\d{1,2})\b")
_LEVEL_NAMES = set(_ORDINAL.values()) | {"GROUND", "LOWER", "UPPER", "MAIN", "TOP", "BASEMENT", "CELLAR", "ROOF",
                                         "MEZZANINE", "PENTHOUSE", "FLOOR", "FLOORS", "LEVEL", "LEVELS", "STORY", "STOREY"}
_VIEW_STOP = {"WHAT", "WHICH", "WHERE", "THE", "AND", "ARE", "THAT", "THIS", "THERE", "FROM", "WITH", "SHOW", "LIST",
              "KEYNOTE", "KEYNOTES", "NOTE", "NOTES", "LEGEND", "SHEET", "PLAN", "PLANS", "VIEW", "FLOOR", "LEVEL", "DOES",
              "COMES", "COME", "OUT", "SAY", "SAYS", "MEAN", "TAGS", "TAGGED", "DRAWN", "SHOWN", "APPLY", "APPLIES",
              "ONLY", "ALL", "EVERY", "TELL", "GIVE"}


def levels_named(text: str, short: bool = False) -> set[str]:
    """The building levels a text names, normalized ("2nd floor", "level 2", "second floor" -> SECOND; "roof plan"
    -> ROOF). ``short`` also reads L2 (a question's shorthand; a title's L18 is a grid or view number)."""
    t = " ".join(str(text or "").upper().replace("-", " ").split())
    out = set()
    for rx in _LEVEL_RX:
        for m in rx.finditer(t):
            g = m.group(1) if m.groups() else m.group(0)
            out.add(_ORDINAL.get(g, g))
    if short:
        out |= {_ORDINAL.get(g, g) for g in _LEVEL_SHORT.findall(t) if g in _ORDINAL}
    return out


def strip_levels(text: str) -> str:
    """The text without the level phrases it names ("gypsum ceiling on the second floor" -> "gypsum ceiling on the"):
    a level is where, not what (a "floor tile" keeps its FLOOR)."""
    t = " ".join(str(text or "").split())
    for rx in _LEVEL_RX[:3]:
        t = rx.sub(" ", t.upper()) if rx.search(t.upper()) else t
    return " ".join(t.split())


def _title_stems(text) -> set[str]:
    return {w[:5] for w in re.findall(r"[A-Z]{4,}", str(text or "").upper())}


def _has(word: str, stems: set[str]) -> bool:
    """A question's word in a title's words, either a prefix of the other ("DEMO" / "DEMOLITION")."""
    return any(s.startswith(word) or word.startswith(s) for s in stems)


def sheet_views(v: _View, sid: str) -> list[dict]:
    """The titled views read on a sheet: [{view, title, ref, detail, bbox}] (record facts.views_read)."""
    return list(((v.E.get(f"sheet:{sid}") or {}).get("facts") or {}).get("views_read") or [])


def views_named(v: _View, query: str, sheet_ids=None) -> list[dict]:
    """The titled views a question names, on ``sheet_ids`` (every sheet when None): by level ("second floor", "level
    2"), by the view's printed number ("A18"), else by its title's words; narrowed by the title words the question
    adds that tell the candidates apart ("ceiling", "demolition"). [] when it names none or cannot tell them apart.
    Each: {sheet_id, sheet, view, title, ref, detail}."""
    q = str(query or "")
    sids = list(sheet_ids) if sheet_ids is not None else [e["key"] for e in _kind(v, "sheet")]
    allv = [{**x, "sheet_id": sid, "sheet": v.number.get(sid, sid)} for sid in sids for x in sheet_views(v, sid)]
    if not allv:
        return []
    asked = levels_named(q, short=True)
    words = {w[:5] for w in re.findall(r"[A-Z]{4,}", q.upper()) if w not in _VIEW_STOP}
    sheet_nos = {canonical(n) for n in v.number.values() if n}
    refs = {canonical(t) for t in re.findall(r"\b[A-Z]{1,2}-?\d{1,2}[A-Z]?\b", q.upper())} - sheet_nos
    if asked:
        cands = [x for x in allv if levels_named(x["title"]) & asked]
    elif refs:
        cands = [x for x in allv if x.get("ref") and canonical(x["ref"].split("/")[0]) in refs]
    else:
        scored = [(sum(_has(w, _title_stems(x["title"])) for w in words), x) for x in allv]
        best = max((s for s, _ in scored), default=0)
        cands = [x for s, x in scored if s == best] if best >= 2 else []
        if len(cands) > 1:
            return []           # several views carry the question's words equally: none is named
    if len(cands) > 1:
        tell = {w for w in words if any(_has(w, _title_stems(x["title"])) for x in cands)
                and not all(_has(w, _title_stems(x["title"])) for x in cands)}
        narrowed = [x for x in cands if tell and all(_has(w, _title_stems(x["title"])) for w in tell)]
        cands = narrowed or cands
    return cands


def drawn_views(e: dict, sheet_id: str = "") -> dict:
    """Where an entity's drawn tags are, by titled view (on ``sheet_id`` only, when given): {views: [label],
    outside: n (tags not inside a titled view), unplaced: n (tags counted but not located)}."""
    f = (e or {}).get("facts") or {}
    views = [x["view"] for x in f.get("drawn_in_views") or [] if not sheet_id or x.get("sheet_id") == sheet_id]
    outside = sum(int(x.get("tags") or 0) for x in f.get("drawn_outside_views") or []
                  if not sheet_id or x.get("sheet_id") == sheet_id)
    return {"views": list(dict.fromkeys(views)), "outside": outside, "unplaced": int(f.get("drawn_tags_unplaced") or 0)}


def view_words(dv: dict, located: bool = True) -> list[str]:
    """``drawn_views`` as the answer says it: each view by its title, then the tags not inside a titled view."""
    out = list(dv["views"])
    if dv["outside"]:
        out.append(f"{dv['outside']} tag(s) {NOT_IN_VIEW}")
    if dv["unplaced"] and located:
        out.append(f"{dv['unplaced']} more tag(s) counted whose view is not known")
    return out


def drawn_view_facts(e: dict) -> dict:
    """An answer's fields for where an entity's tags are drawn: drawn_in_views [{view, sheet, tags}],
    drawn_not_in_titled_view [{sheet, tags, say}], drawn_tags_view_unknown n. Empty when no tag is located."""
    f = (e or {}).get("facts") or {}
    out = {}
    if f.get("drawn_in_views"):
        out["drawn_in_views"] = [{"view": x["view"], "sheet": x.get("sheet"), "tags": x.get("tags")} for x in f["drawn_in_views"]]
    if f.get("drawn_outside_views"):
        out["drawn_not_in_titled_view"] = [{"sheet": x.get("sheet"), "tags": x.get("tags"), "say": NOT_IN_VIEW}
                                           for x in f["drawn_outside_views"]]
    if out and f.get("drawn_tags_unplaced"):
        out["drawn_tags_view_unknown"] = f["drawn_tags_unplaced"]
    return out


def view_fit(e: dict, sheet_id: str, asked: list[dict]) -> str:
    """in | not | unknown: whether the entity is drawn in one of the ``asked`` views of ``sheet_id``. Tags counted
    past what the record locates leave it unknown (kept, never said not drawn)."""
    mine = {x["view"] for x in asked if x["sheet_id"] == sheet_id}
    dv = drawn_views(e, sheet_id)
    if mine & set(dv["views"]):
        return "in"
    return "unknown" if dv["unplaced"] else "not"


def drawn_entity_of_row(v: _View, rid: str) -> dict | None:
    """The entity whose tags a schedule / legend row's key is drawn as: the keynote of the row's own legend (same
    schedule and key), else the code the row defines."""
    idx = v.__dict__.get("_row_drawn")
    if idx is None:
        idx = {}
        for e in _kind(v, "note"):
            f = e["facts"]
            if f.get("schedule") and f.get("key"):
                idx.setdefault((f["schedule"], canonical(f["key"])), e)
        v.__dict__["_row_drawn"] = idx
    f = (v.E.get(rid) or {}).get("facts") or {}
    got = idx.get((f.get("schedule"), canonical(f.get("key"))))
    if got is not None:
        return got
    for lk in v.ins(rid, "defined_by"):
        e = v.E.get(lk["from"])
        if e and e["kind"] in ("code", "opening") and lk["method"] != "near_key":
            return e
    return None


def view_split(v: _View, sched: dict, x: dict, query: str) -> None:
    """A keynote legend's rows (a schedule whose rows are keynotes drawn as tags) with the titled views each is drawn
    in; when the question names a view of its sheet, only the rows drawn in that view are kept and the others listed
    as not drawn there. Every trade's keynote legend; nothing is changed for a sheet with no titled view read."""
    sid = x.get("sheet_id") or ""
    views_here = sheet_views(v, sid) if sid else []
    if not views_here:
        return
    by_key = {}
    for rid in (sched.get("facts") or {}).get("row_ids") or []:
        de = drawn_entity_of_row(v, rid)
        if de is not None and (de["kind"] == "note" or x.get("kind") == "keynotes"):
            by_key[str((v.E.get(rid) or {}).get("facts", {}).get("key") or "")] = de
    if not by_key:
        return
    x["views_on_sheet"] = [w["view"] for w in views_here]
    for r in x.get("rows") or []:
        de = by_key.get(str(r.get("row") or ""))
        if de is not None:
            r["drawn_in_views"] = view_words(drawn_views(de, sid)) or [f"no tag of it is drawn on {x.get('sheet')}"]
    asked = views_named(v, query, [sid])
    if not asked:
        return
    keep, gone = [], []
    for r in x.get("rows") or []:
        de = by_key.get(str(r.get("row") or ""))
        fit = view_fit(de, sid, asked) if de is not None else "unknown"
        (gone if fit == "not" else keep).append(r)
        if fit == "unknown":
            r["view_check"] = "where its tags are drawn is not fully known: check the sheet"
    names = ", ".join(a["view"] for a in asked)
    x["view_asked"] = [a["view"] for a in asked]
    x["rows"] = keep
    x["rows_in_view"] = len(keep)
    x["rows_not_drawn_in_view"] = [{"row": r["row"], "text": max((str(c) for c in (r.get("cells") or {}).values()
                                                                  if str(c) != str(r["row"])), key=len, default=""),
                                    "drawn_in": r.get("drawn_in_views") or []} for r in gone]
    x["say_view"] = (f"{len(keep)} of the {x.get('row_count')} rows of the {x.get('schedule')} ({x.get('sheet')}) are drawn "
                     f"in {names}" + (f"; not drawn in it: {', '.join(g['row'] for g in x['rows_not_drawn_in_view'])} "
                                      "(their tags are drawn elsewhere on the sheet, or not at all)" if gone else "")
                     + ". The legend is shared by the sheet's views; a row applies to a view only where its tag is drawn.")


def _spec_view(v: _View, sid: str, code_key: str = "") -> dict:
    sp = v.E.get(sid) or {}
    f = sp.get("facts") or {}
    from .specs import ordered_products
    products = [p for p in ordered_products(f.get("products") or [])
                if not code_key or not p.get("codes") or code_key in p.get("codes")]
    return {"section": f.get("number"), "title": f.get("title"),
            "products": [{"text": p["text"][:200], "source": v.src(p.get("source")),
                          **({"role": p["role"]} if p.get("role") else {})} for p in products[:6]],
            "source": v.src((sp.get("sources") or [None])[0])}


def _not_in_record(what: str, query: str, searched: list[str], suggestions=(), read=None) -> dict:
    return {"status": "not_in_record", "query": query, "searched": searched,
            "suggestions": list(suggestions)[:8],
            "say": f"{what} {query!r} is not in the project record.",
            "next_read": read or {"tool": "search_drawings", "arguments": {"q": query},
                                  "why": "one bounded look at the drawings, only if the person wants it checked there"},
            "sources": []}


def _state(v: _View) -> dict:
    return {"record_state": v.r.get("state"), "record_built_at": v.r.get("built_at")}


# ── shared: near keys, unplaced callouts, scope keys, the pages to read ────

def _kind(v: _View, kind: str) -> list[dict]:
    cache = v.__dict__.setdefault("_by_kind", {})
    if kind not in cache:
        cache[kind] = [e for e in v.E.values() if e["kind"] == kind]
    return cache[kind]


def _definitions(v: _View, eid: str) -> list[str]:
    out = []
    for lk in v.outs(eid, "defined_by"):
        t = v.E.get(lk["to"]) or {}
        f = t.get("facts") or {}
        sheet = v.number.get(f.get("sheet") or (t.get("sheet_ids") or [""])[0], "")
        if t.get("kind") == "row":
            out.append(f"{f.get('table_title') or 'schedule'} row ({sheet})" + (" [one letter off]" if lk["method"] == "near_key" else ""))
        elif t.get("kind") == "legend":
            out.append(f"{f.get('legend_title') or 'legend'} ({sheet}): {str(f.get('description') or '')[:80]}"
                       + (" [one letter off]" if lk["method"] == "near_key" else ""))
    return out[:3]


def near_keys(v: _View, eid: str) -> list[dict]:
    """Codes in the record one letter from this one (same number): PTF-2 / PFT-2, PBT-1 / PTB-1. Each with what defines
    it and where it is drawn, so an answer names the twin instead of silently picking one."""
    e = v.E.get(eid) or {}
    if e.get("kind") != "code":
        return []
    key = e["key"].split("@")[0]
    out, seen = [], set()

    def add(other_id, how):
        other = v.E.get(other_id) or {}
        label = other.get("label") or other_id
        if other_id == eid or label in seen:
            return
        seen.add(label)
        out.append({"code": label, "id": other_id, "how": how, "defined_by": _definitions(v, other_id),
                    "drawn_on": v.sheets(other_id)[:6], "confirmed_same": False})
    # transposed letters (PTF-2 / PFT-2, PBT-1 / PTB-1): the classic typo, between any two codes of the record that are
    # not rows of one schedule (two rows of one table are two products)
    my_scheds = {(v.E.get(lk["to"]) or {}).get("facts", {}).get("schedule") for lk in v.outs(eid, "defined_by", "row")
                 if lk["method"] != "near_key"}
    for other in _kind(v, "code"):
        okey = other["key"].split("@")[0]
        if other["id"] == eid or okey == key:
            continue
        if resolve.near_key(key, okey) == "letters transposed":
            theirs = {(v.E.get(lk["to"]) or {}).get("facts", {}).get("schedule") for lk in v.outs(other["id"], "defined_by", "row")
                      if lk["method"] != "near_key"}
            if not (my_scheds - {None}) & (theirs - {None}):
                add(other["id"], "letters transposed")
    # the record's own one-letter-off links, both ways: this code has no definition but a near one, or a drawn code
    # with no definition of its own points at this code's row or legend
    for lk in v.outs(eid, "defined_by"):
        if lk["method"] == "near_key":
            target = v.E.get(lk["to"]) or {}
            twin = f"code:{canonical(target.get('facts', {}).get('key') or target.get('facts', {}).get('code') or '')}"
            add(twin if twin in v.E else lk["to"], "one letter off (the record's near key)")
    for lk in v.outs(eid, "defined_by"):
        if lk["method"] != "near_key":
            for back in v.ins(lk["to"], "defined_by", "code"):
                if back["method"] == "near_key":
                    add(back["from"], "one letter off (the record's near key)")
    return out[:6]


_UNPLACED = re.compile(r"Finish callout (.+?) on (\S+) at \(([\d.]+), ([\d.]+)\) is linked to no room: (.+?)\.?$")


def unplaced_callouts(v: _View, room_eid: str) -> list[dict]:
    """Finish callout stacks printed near this room that the record did not tie to any room (no tag beside them, two
    rooms about as near, a leader to elsewhere): candidates for the person to confirm, never the room's finishes."""
    out = []
    for u in v.r.get("unresolved") or []:
        if u.get("kind") != "stack_unplaced" or room_eid not in (u.get("candidates") or []):
            continue
        m = _UNPLACED.match(str(u.get("why") or ""))
        if not m:
            continue
        x, y = float(m.group(3)), float(m.group(4))
        out.append({"codes": [c.strip() for c in m.group(1).split("/")], "sheet": m.group(2),
                    "sheet_id": str(u.get("entity_id") or "")[6:], "at": [x, y],
                    "rank": u["candidates"].index(room_eid) + 1, "of_rooms": [v.label(c) for c in u["candidates"]][:3],
                    "why": m.group(5), "confirmed": False})
    out.sort(key=lambda c: (c["rank"], c["sheet"], c["at"][1]))
    return out[:8]


def scope_keys(v: _View, sheet_ids) -> list[dict]:
    """Scope legends ("CROSS HATCH INDICATES AREAS NOT PART OF SCOPE") printed on these sheets. The record does not tie
    a hatch to a room, so a scope question carries them with the sheets to look at."""
    ids = set(sheet_ids or [])
    out = []
    for e in _kind(v, "scope_key"):
        if set(e.get("sheet_ids") or []) & ids:
            sid = (e.get("sheet_ids") or [""])[0]
            if any(o["sheet_id"] == sid and o["text"] == (e["facts"].get("description") or e["label"]) for o in out):
                continue
            out.append({"text": e["facts"].get("description") or e["label"], "sheet": v.number.get(sid, sid), "sheet_id": sid,
                        "source": v.src((e.get("sources") or [None])[0]) or {"sheet_id": sid, "bbox_norm": (e["facts"].get("swatch") or {}).get("bbox_norm")}})
    return out[:8]


def _crop(boxes, pad: float = 0.04, min_w: float = 0.16, min_h: float = 0.10) -> dict | None:
    boxes = [b for b in boxes or [] if isinstance(b, (list, tuple)) and len(b) == 4]
    if not boxes:
        return None
    x0, y0 = min(b[0] for b in boxes) - pad, min(b[1] for b in boxes) - pad
    x1, y1 = max(b[2] for b in boxes) + pad, max(b[3] for b in boxes) + pad
    if x1 - x0 < min_w:
        c = (x0 + x1) / 2
        x0, x1 = c - min_w / 2, c + min_w / 2
    if y1 - y0 < min_h:
        c = (y0 + y1) / 2
        y0, y1 = c - min_h / 2, c + min_h / 2
    x0, y0, x1, y1 = max(0.0, x0), max(0.0, y0), min(1.0, x1), min(1.0, y1)
    return {"x0": round(x0, 4), "y0": round(y0, 4), "x1": round(x1, 4), "y1": round(y1, 4)}


def page(v: _View, sheet_id: str, boxes=(), why: str = "", **crop_kw) -> dict:
    """A page the record says holds the answer: the sheet, the region (a padded crop around the boxes) and why."""
    return {"sheet_id": sheet_id, "sheet": v.number.get(sheet_id, sheet_id), "crop": _crop(boxes, **crop_kw), "why": why}


def read_args(p: dict) -> dict:
    """read_sheet_text's arguments for one relevant page (its sheet and region)."""
    args = {"sheet_id": p["sheet_id"]}
    if p.get("crop"):
        args["crop"] = dict(p["crop"])
    if p.get("q"):
        args["q"] = p["q"]
    return args


# the sheets that hold a topic, most specific first (a finish plan before any floor plan; an RCP for ceilings)
_TOPIC_SHEETS = {"floor": (r"FINISH",), "base": (r"FINISH",), "wall": (r"FINISH", r"ELEVATION"), "paint": (r"FINISH",),
                 "finish": (r"FINISH",), "scope": (r"FINISH", r"FLOOR PLAN"), "ceiling": (r"CEILING|RCP|REFLECTED",),
                 "door": (r"DOOR", r"FLOOR PLAN"), "area": (r"LIFE SAFETY|CODE|OCCUPAN|AREA", r"FLOOR PLAN")}
_ANY_SHEETS = (r"FINISH", r"(?<!DEMOLITION )FLOOR PLAN", r"CEILING|RCP|REFLECTED")


def _sheet_titles(v: _View, sid: str) -> str:
    f = (v.E.get(f"sheet:{sid}") or {}).get("facts") or {}
    resolved = resolved_of(f).get("title") or "" if f else ""
    return " ".join([str(f.get("title") or "")] + ([resolved] if resolved != f.get("title") else [])
                    + [str(t) for t in f.get("view_titles") or []]).upper()


def _topic_rank(v: _View, sid: str, topic: str) -> int:
    titles = _sheet_titles(v, sid)
    f = (v.E.get(f"sheet:{sid}") or {}).get("facts") or {}
    for i, rx in enumerate(_TOPIC_SHEETS.get(topic) or _ANY_SHEETS):
        if re.search(rx, titles):
            # an architectural, non-demolition sheet first
            return i * 4 + ((f.get("discipline") or resolved_of(f).get("discipline")) not in ("architectural", "general")) * 2 \
                + (f.get("role") == "demolition")
    return 99


def room_pages(v: _View, rooms: list[dict], topic: str = "") -> list[dict]:
    """The sheets to read for these rooms, the topic's sheets first (finish plan for finishes, RCP for ceilings), each
    cropped around the rooms' tags on that sheet and any finish callouts printed near them that went to no room."""
    boxes = defaultdict(list)
    for e in rooms:
        for s in e.get("sources") or []:
            if s.get("sheet_id") and s.get("bbox_norm"):
                boxes[s["sheet_id"]].append(s["bbox_norm"])
        for c in unplaced_callouts(v, e["id"]):
            if c["rank"] == 1 and c["sheet_id"] in boxes:
                x, y = c["at"]
                boxes[c["sheet_id"]].append([x - 0.005, y - 0.005, x + 0.005, y + 0.005])
    ranked = sorted((sid for sid in boxes if _topic_rank(v, sid, topic) < 99),
                    key=lambda sid: (_topic_rank(v, sid, topic), -len(boxes[sid]), v.number.get(sid, sid)))
    out = [page(v, sid, boxes[sid], f"the room tag{'s' if len(rooms) > 1 else ''} on {v.number.get(sid, sid)} "
                f"({' '.join(_sheet_titles(v, sid).split()[:8]).lower()})", pad=0.05) for sid in ranked[:2]]
    if topic and not any(_topic_rank(v, sid, topic) < 4 for sid in ranked[:2]):
        # the topic's own sheet does not carry these rooms' tags in the record (room areas printed on a life safety
        # plan): that sheet, whole, on the rooms' levels, ahead of the tagged ones
        levels = {lv for e in rooms for lv in (e["facts"].get("levels") or [])}
        extra = [e for e in _kind(v, "sheet") if _topic_rank(v, e["key"], topic) < 4 and not e["facts"].get("superseded_by")
                 and (not levels or not e["facts"].get("levels") or set(e["facts"]["levels"]) & levels)]
        out = [page(v, e["key"], [], f"the {topic} sheet {e['facts'].get('number')} "
                    f"({' '.join(_sheet_titles(v, e['key']).split()[:8]).lower()}); the record has no tag of these rooms on it")
               for e in extra[:1]] + out
    return out[:3]


def _with_relevant(out: dict, pages: list[dict]) -> dict:
    """A partial or not_in_record answer carries the exact pages the record says are relevant and the one bounded read
    of them (read_sheet_text of the first page's region), so the answer is completed from evidence, not a search."""
    pages = [p for p in pages if p and p.get("sheet_id")][:3]
    if pages:
        out["relevant_pages"] = pages
        if out.get("status") in ("partial", "not_in_record"):
            out["next_read"] = {"tool": "read_sheet_text", "arguments": read_args(pages[0]),
                                "why": f"the record's relevant page for this: {pages[0]['why']}"}
    return out


# ── lookup_mark ─────────────────────────────────────────────────────────────

_MARK_KINDS = ("code", "opening", "hardware_set")


def _marks(v: _View, mark: str) -> list[dict]:
    hw = re.match(r"^\s*(?:hardware\s+|hw\s+|hdwr?\s+)?(?:set|group)\s*(?:no\.?|#)?\s*(\S+)\s*$", str(mark or ""), re.I)
    if hw:
        from .plans import hw_key
        k = hw_key(hw.group(1))
        sets = [e for e in _kind(v, "hardware_set") if hw_key(e["key"]) == k]
        if sets:
            return sets
    asked = re.sub(r"^\s*(?:type|mark|code|tag)\s+", "", str(mark or ""), flags=re.I)
    key = canonical(asked)
    hits = []
    for e in v.E.values():
        if e["kind"] not in _MARK_KINDS:
            continue
        base = canonical(e["key"].split("@")[0])
        if base == key or key in [canonical(a) for a in e["facts"].get("aliases") or []]:
            if not same_mark(asked, e["label"]) and not any(same_mark(asked, a) for a in e["facts"].get("aliases") or []):
                continue        # A-1-1 is not A11 / A-11: the same characters, another mark
            hits.append(e)
    if not hits and re.search(r"[A-Z]", key) and re.search(r"\d", key) and len(re.findall(r"\d+", mark_shape(asked))) == 1:
        # (a mark with two number groups, A-1-1, is never matched by its characters alone: A-1-1 is not A11)
        # the mark as the schedule prints it with a status ("EWH-1 (E)"), or one of several marks a row is keyed by
        # ("WC-1LA WC-1RA WC-1R", "HS-1, DS-1", "UR-1 ADA"): the same mark, never a near one
        from .marks import mark_core, mark_tokens
        core = mark_core(asked)
        for e in v.E.values():
            if e["kind"] not in ("code", "opening"):
                continue
            label = str(e.get("label") or "")
            if mark_core(label) == core or core in {k for k, _ in mark_tokens(label)} or core in {
                    canonical(t) for t in re.split(r"[\s,/&;]+", printed(label)) if re.search(r"\d", t)}:
                hits.append(e)
        if not hits and re.fullmatch(r"[A-Z]{1,5}\d{1,3}", key):
            # WC-1 asked, the schedule keys WC-1LA / WC-1RA / WC-1R: its lettered variants, each named
            hits = [e for e in _kind(v, "code") if any(re.fullmatch(re.escape(key) + r"[A-Z]{1,3}", k) for k in
                                                       {canonical(e["key"].split("@")[0])} | {x for x, _ in mark_tokens(e["label"])})]
    if not hits and re.fullmatch(r"[A-Z]{2,5}", key):
        # a family named without its number ("the LVT", "ACT ceiling tile"): every code of that prefix
        hits = [e for e in _kind(v, "code") if re.fullmatch(re.escape(key) + r"\d{1,3}[A-Z]?", canonical(e["key"].split("@")[0]))]
    return sorted(hits, key=lambda e: (_MARK_KINDS.index(e["kind"]), e["id"]))[:6]


def mark_shape(text) -> str:
    """A mark with its separators made one: a space, a dot, a dash or none between letters and digits are the same
    (EUH 1, EUH-1, EUH1 → EUH-1), but a separator between two digit groups is kept (A-1-1 → A-1-1, A11 → A-11)."""
    t = re.sub(r"[\s.\u2010-\u2014-]+", "-", str(text or "").upper().strip(" -."))
    t = re.sub(r"(?<=[A-Z])(?=\d)|(?<=\d)(?=[A-Z]{2,})", "-", t)
    return re.sub(r"-+", "-", t)


def canvas_conditions(project_id: str, project_dir: Path | None, marks: list) -> list[dict]:
    """The takeoff canvas's conditions for a mark, by its tag (PT-1 = the condition tagged PT-1): read from the canvas
    itself, so a condition made by hand is known before (or without) a record refresh links it. Live 2026-11-21: the
    canvas held PT-1 with two runs on A105 and lookup_mark said "PT-1 has no takeoff conditions"."""
    from . import inputs
    try:
        doc, _state = inputs.canvas(_dir(project_id, project_dir))
    except Exception:   # noqa: BLE001 - no canvas: no conditions to add
        return []
    marks = [m for m in marks if m]
    shapes = doc.get("shapes") or []
    out = []
    for c in doc.get("conditions") or []:
        tag = str(c.get("finish_tag") or c.get("name") or "").strip()
        if not tag or not any(same_mark(tag, m) for m in marks):
            continue
        mine = [x for x in shapes if x.get("condition_id") == c.get("id")]
        totals: dict[str, float] = {}
        for x in mine:
            got = x.get("computed") or {}
            role = x.get("measure_role") or "floor_area"
            key, unit = {"surface_area": ("area_sf", "SF wall"), "floor_area": ("area_sf", "SF"),
                         "linear": ("perimeter_lf", "LF"), "count": ("count", "EA")}.get(role, ("area_sf", "SF"))
            val = got.get(key, 1 if role == "count" else 0)
            if isinstance(val, (int, float)):
                totals[unit] = totals.get(unit, 0.0) + float(val)
        mult = float(c.get("multiplier") or 1)
        out.append({"condition": tag, "condition_id": c.get("id"), "trade": c.get("trade"), "source": "takeoff canvas",
                    "shapes": len(mine),
                    "quantities": [{"value": round(t * mult, 2), "unit": u, "status": "measured"} for u, t in totals.items()]})
    return out


def same_mark(a, b) -> bool:
    """Two printings of one mark (see mark_shape): EUH 1 = EUH-1 = EUH1; A1 is not A-1-1; A11 is not A-1-1."""
    sa, sb = mark_shape(a), mark_shape(b)
    if sa == sb:
        return True
    groups = lambda s: len(re.findall(r"\d+", s))     # noqa: E731
    return canonical(a) == canonical(b) and groups(sa) == groups(sb) == 1


def _variants(v: _View, e: dict) -> list[dict]:
    """Rows of the same schedule that print this mark as their base ("CE: SAME AS TYPE C WITH BATTERY", "AE"): the
    variants a person asking about type C also needs."""
    key = canonical(e["key"].split("@")[0])
    if not key:
        return []
    rows = [lk["to"] for lk in v.outs(e["id"], "defined_by", "row") if lk["method"] != "near_key"]
    scheds = {(v.E[r]["facts"] or {}).get("schedule") for r in rows if r in v.E}
    out = []
    same = re.compile(r"\b(?:SAME AS|SIMILAR TO|EQUAL TO|LIKE)\s+(?:TYPE\s+|FIXTURE\s+|MARK\s+)?" + re.escape(e["label"].upper()) + r"\b")
    for s in scheds:
        for rid in ((v.E.get(s) or {}).get("facts") or {}).get("row_ids") or []:
            if rid in rows or rid not in v.E:
                continue
            rf = v.E[rid]["facts"]
            rk = canonical(rf.get("key"))
            text = " ".join(str(x) for x in (rf.get("cells") or {}).values()).upper()
            if (rk.startswith(key) and len(rk) - len(key) in (1, 2) and rk[len(key):].isalpha()) or same.search(text):
                out.append(_row_view(v, rid))
    return out[:4]


# ── every row of a mark, across schedules and disciplines ──────────────────

# what a schedule column holds, by its header: the fields an answer says which row supplies
FIELD_ROLES = (
    ("manufacturer", re.compile(r"\bMANUF\w*|\bMFR\b|\bMFGR?\b\.?|\bMAKE\b|\bVENDOR\b|\bBRAND\b", re.I)),
    ("model", re.compile(r"\bMODEL\b|\bCATALOG\b|\bCAT\.?\s*(?:NO|#)|\bPART\s*(?:NO|#)|\bSERIES\b|\bSTYLE\b|\bPRODUCT\b", re.I)),
    ("description", re.compile(r"\bDESCRIPTION\b|\bFIXTURE\b|^\s*ITEM\b|\bEQUIPMENT\b|\bFUNCTION\b|^\s*TYPE\s*$", re.I)),
    ("location", re.compile(r"\bLOCATION\b|^\s*ROOM\b|\bAREA\s+SERVED\b|\bSERVES\b", re.I)),
    ("electrical", re.compile(r"\bVOLT|\bV/PH|\bPHASE\b|\bPH\b|\bHZ\b|\bKW\b|\bKVA\b|^\s*VA\b|\bAMP|\bMCA\b|\bMOCP\b|\bFLA\b|"
                              r"\bBREAKER\b|\bCIRCUIT|\bCKT\b|\bPANEL\b|\bHP\b|\bDISC\w*|\bELECTRIC|\bWATTS?\b|\bPOLES?\b|\bTRIP\b", re.I)),
    ("capacity", re.compile(r"\bGAL|\bGPM\b|\bGPH\b|\bCFM\b|\bMBH\b|\bBTU|\bTONS?\b|\bCAPACITY\b|\bSTORAGE\b|\bRECOVERY\b|"
                            r"\bFLOW\b|\bINPUT\b|\bOUTPUT\b|\bVOLUME\b|\bTANK\b", re.I)),
    ("mounting", re.compile(r"\bMOUNT\w*|\bHEIGHT\b|\bAFF\b", re.I)),
    ("size", re.compile(r"\bSIZE\b|\bDIMENSION|\bWIDTH\b|\bDEPTH\b", re.I)),
    ("remarks", re.compile(r"\bREMARKS?\b|\bNOTES?\b|\bCOMMENTS?\b", re.I)),
)
_SUPPLY_ROLES = ("manufacturer", "model")      # the fields a "not printed" is said for only after every row is read


def field_roles(column: str) -> list[str]:
    """The fields a column holds ("MAKE AND MODEL NO." → manufacturer and model); the first other role otherwise."""
    hits = [role for role, rx in FIELD_ROLES if rx.search(str(column or ""))]
    lead = [r for r in hits if r in _SUPPLY_ROLES]
    return lead or hits[:1]


def _discipline(v: _View, sheet_id: str) -> str:
    return ((v.E.get(f"sheet:{sheet_id}") or {}).get("facts") or {}).get("discipline") or ""


def _title(v: _View, sid) -> str:
    s = v.E.get(sid or "") or {}
    return str((s.get("facts") or {}).get("title") or s.get("label") or "")


def _row_brief(v: _View, rid: str, **extra) -> dict:
    rv = _row_view(v, rid)
    sid = ((v.E.get(rid) or {}).get("facts") or {}).get("sheet") or ""
    return {**rv, "id": rid, "discipline": _discipline(v, sid), **extra}


def _defining_rows(v: _View, eid: str) -> list[str]:
    return [lk["to"] for lk in v.outs(eid, "defined_by") if v.E.get(lk["to"], {}).get("kind") == "row"
            and lk["method"] != "near_key" and not v.E[lk["to"]]["facts"].get("excluded")]


def _different_items(v: _View, a: str, b: str) -> bool:
    """Two codes of one mark that the record says name different items (a mark_mismatch "names different items")."""
    for u in v.r.get("unresolved") or []:
        if u.get("kind") == "mark_mismatch" and {u.get("entity_id")} | set(u.get("candidates") or []) >= {a, b} \
                and "names different items" in str(u.get("why") or ""):
            return True
    return False


def mark_union(v: _View, e: dict) -> dict:
    """Everything the schedules print about one mark, gathered before the question is answered: its own rows; the same
    mark on another discipline's schedule describing the same item (an accessory schedule without a model, the electrical
    connection schedule with it); the rows of other schedules that name it (a panel circuit "WH-1 - JANITOR 107", a
    connection schedule's MARK column); the panel circuits it is served from; and one hop from its rows to the marks they
    name ("TANK VOLUME: ST-1" → ST-1's row). `fields` says which row supplies which field; `not_printed` lists a maker /
    model no row of any schedule prints."""
    eid = e["id"]
    own = _defining_rows(v, eid)
    # one mark on several schedules (WH-1 on the plumbing schedule and the electrical connection schedule; the record
    # splits it by family) is one item when no review item calls them different items and their rows' item words agree,
    # or, for a mark of two or more letters, one row carries no item words; a one-letter type (lighting A / accessory A)
    # needs the same words
    base = canonical(e["key"].split("@")[0])
    from .marks import _POINTER, _item_words
    mine = {w for r in own[:1] for w in _item_words(v.E[r])}
    lettered = bool(re.fullmatch(r"[A-Z]{2,5}\d{1,3}[A-Z]{0,3}", base))
    same = []
    for h in list(e["facts"].get("same_mark_in") or []) + list(e["facts"].get("homonyms") or []):
        if h not in v.E or h in same or h == eid or _different_items(v, eid, h):
            continue
        theirs = {w for r in _defining_rows(v, h)[:1] for w in _item_words(v.E[r])}
        if (mine and theirs and mine & theirs) or (lettered and (not mine or not theirs)):
            same.append(h)
    other_rows = [(x, r) for x in same for r in _defining_rows(v, x) if r not in own]
    named_in, served_by, linked = [], [], []
    seen = set(own) | {r for _, r in other_rows}
    keys = {canonical(e["key"].split("@")[0])} | {canonical(v.E[x]["key"].split("@")[0]) for x in same}
    for x in [eid] + same:
        for lk in v.ins(x, "references") + v.ins(x, "served_by"):
            if v.E.get(lk["from"], {}).get("kind") == "row" and lk["from"] not in seen:
                seen.add(lk["from"])
                said = (lk.get("source") or {}).get("text") or ""
                named_in.append(_row_brief(v, lk["from"], printed_as=said, rel=lk["rel"],
                                           keyed=_keyed_by(v.E[lk["from"]], said, keys)))
        for lk in v.outs(x, "served_by"):
            if v.E.get(lk["to"], {}).get("kind") == "row" and lk["to"] not in seen:
                seen.add(lk["to"])
                served_by.append(_row_brief(v, lk["to"], printed_as=(lk.get("source") or {}).get("text") or "",
                                            panel=_title(v, v.E[lk["to"]]["facts"].get("schedule"))))
    for rid in own + [r for _, r in other_rows]:
        for lk in v.outs(rid, "references") + v.outs(rid, "served_by"):
            t = v.E.get(lk["to"]) or {}
            via = (lk.get("source") or {}).get("text") or ""
            if t.get("kind") == "code":
                rows = [_row_brief(v, r) for r in _defining_rows(v, t["id"])[:2]]
                linked.append({"mark": t["label"], "rel": lk["rel"], "via": via, "from_row": v.label(rid), "rows": rows})
            elif t.get("kind") == "schedule":
                linked.append({"schedule": t["facts"].get("title") or t["label"], "rel": lk["rel"], "via": via,
                               "from_row": v.label(rid), "sheet": t["facts"].get("sheet_number") or v.number.get(t["facts"].get("sheet") or "", "")})
            elif t.get("kind") == "row" and lk["rel"] == "references":
                # a mark keyed by a row of a table that defines no codes (a storage tank table read as a reference table)
                linked.append({"mark": t["facts"].get("key") or t["label"], "rel": lk["rel"], "via": via,
                               "from_row": v.label(rid), "rows": [_row_brief(v, lk["to"])]})
            elif t.get("kind") == "row" and lk["to"] not in seen:
                seen.add(lk["to"])
                served_by.append(_row_brief(v, lk["to"], printed_as=via, panel=_title(v, t["facts"].get("schedule"))))
    rows = [_row_brief(v, r, mark=e["label"]) for r in own] + [_row_brief(v, r, mark=v.label(x)) for x, r in other_rows]
    # the fields come from the rows that ARE this item (its own, the same mark's on other schedules, a row another
    # schedule keys by it); a row that only mentions it (another item's remarks, a panel circuit) is shown, never mixed in
    item_rows_ = rows + [r for r in named_in if r.get("keyed")]
    fields = defaultdict(list)
    for r in item_rows_:
        for col, val in (r.get("cells") or {}).items():
            if canonical(val) == canonical(r.get("row")) or canonical(val) in keys or printed(val) in _EMPTY_CELL \
                    or _POINTER.search(str(val)):
                continue
            for role in field_roles(col):
                if not any(canonical(x["value"]) == canonical(val) for x in fields[role]):
                    fields[role].append({"value": val, "column": col, "schedule": r.get("schedule"), "sheet": r.get("sheet"),
                                         "discipline": r.get("discipline"), "row": r.get("row")})
    out = {"rows": rows, "fields": {k: v_[:4] for k, v_ in fields.items() if v_}}
    if named_in:
        out["named_in"] = named_in[:8]
    if served_by:
        out["served_by"] = served_by[:6]
    if linked:
        out["linked"] = linked[:8]
    schedules = {r.get("schedule") for r in item_rows_}
    out["schedules_read"] = len(schedules)
    maybe = rows_lost_letters(v, base, {r.get("id") for r in item_rows_})
    if maybe:
        out["possible_rows"] = maybe
    missing = [role for role in _SUPPLY_ROLES if not fields.get(role)]
    if missing and rows and e["facts"].get("family") not in ("floor", "base", "wall", "paint", "ceiling", "door_hw"):
        remarks = [x["value"] for x in fields.get("remarks") or [] if re.search(r"[A-Z]{3,}", str(x["value"]))][:2]
        out["not_printed"] = {"fields": missing,
                              "say": f"no column headed {' or '.join(missing)} prints a value for {e['label']} in the "
                                     f"{len(schedules)} schedule(s) that list it"
                                     + (f" (its remarks print: {'; '.join(str(x)[:120] for x in remarks)})" if remarks else "")
                                     + (f"; but {'; '.join(m['why'] for m in maybe)}" if maybe else "")}
    return out


def rows_lost_letters(v: _View, key: str, have=()) -> list[dict]:
    """Rows a schedule prints for this mark whose key was read without its letters (L-1 read as "-1"): in a schedule of
    lettered marks that has no row of this mark's prefix, a row keyed only by this mark's number. Candidates, said as
    such, never merged."""
    m = re.fullmatch(r"([A-Z]{1,5})(\d{1,3})([A-Z]{0,3})", key or "")
    if not m:
        return []
    pre, number = m.group(1), m.group(2) + m.group(3)
    out = []
    for s in _kind(v, "schedule"):
        f = s["facts"]
        if f.get("kind") in ("panel", "title_block", "non_schedule", "revisions", "sheet_index", "reference_table", "keynotes",
                             "room_finish", "door", "window", "hardware", "room_schedule"):
            continue
        keys = [(rid, str((v.E.get(rid) or {}).get("facts", {}).get("key") or "")) for rid in f.get("row_ids") or []]
        lettered = [k for _, k in keys if re.match(r"^\s*[A-Z]{1,5}\s*[-‐-―]?\s*\d", k)]
        if len(lettered) < 2 or any(re.match(r"^\s*" + pre + r"\s*[-‐-―]?\s*\d", k) for k in lettered):
            continue
        for rid, k in keys:
            if rid in have:
                continue
            if re.fullmatch(r"\s*[-‐-―.]?\s*" + re.escape(number) + r"\s*", k, re.I):
                out.append({**_row_brief(v, rid), "why": f"row \"{k.strip()}\" of the {f.get('title') or 'schedule'} "
                            f"({f.get('sheet_number') or v.number.get(f.get('sheet') or '', '')}) was read without its "
                            f"letters and may be {v.label('code:' + key) if 'code:' + key in v.E else key}: check the sheet"})
    return out[:2]


_EMPTY_CELL = {"", "-", "--", "---", "N/A", "NA", "NONE", "—", "–", "TBD"}
_KEY_COL = re.compile(r"^\s*(?:MARK|TAG|NO\.?|NUMBER|ITEM|TYPE|SYMBOL|UNIT|DESIGNATION|EQUIP\w*\s*(?:NO\.?|#|MARK|TAG|ID)?|"
                      r"FIXTURE\s*(?:MARK|TAG|NO\.?|TYPE)?)\s*:", re.I)


def _keyed_by(row: dict, said: str, keys: set) -> bool:
    """A row of another schedule that is keyed by this mark (its key, or a MARK / TAG / NO. column, prints it): the same
    item listed there, not a mention in another item's row."""
    from .marks import mark_tokens
    if keys & {k for k, _ in mark_tokens((row.get("facts") or {}).get("key"))}:
        return True
    return bool(_KEY_COL.match(said or ""))


def rows_naming(v: _View, key: str, limit: int = 8) -> list[dict]:
    """Rows of any schedule whose cells print this mark, or its lettered variants (WC-1 -> WC-1LA, WC-1RA), when no code
    of the record carries it: a row keyed by several marks ("WC-1LA WC-1RA WC-1R"), "PMP-2, WATER HEATER" on a panel,
    a connection schedule's MARK column. Each says whether the row is keyed by it (`keyed`) or only names it."""
    from .marks import mark_tokens
    variant = re.compile(re.escape(key) + r"[A-Z]{0,3}$") if re.fullmatch(r"[A-Z]{1,5}\d{1,3}", key) else None
    out = []
    for e in _kind(v, "row"):
        f = e["facts"]
        kind = ((v.E.get(f.get("schedule") or "") or {}).get("facts") or {}).get("kind")
        if kind in ("title_block", "non_schedule", "revisions", "sheet_index") or f.get("excluded"):
            continue
        for col, val in (f.get("cells") or {}).items():
            toks = {k for k, _ in mark_tokens(val)}
            mine = {k for k in toks if k == key or (variant is not None and variant.match(k))}
            if mine:
                said = f"{col}: {printed(val)}"[:200]
                keyed = bool({k for k, _ in mark_tokens(f.get("key"))} & mine) or bool(_KEY_COL.match(said))
                out.append(_row_brief(v, e["id"], printed_as=said, keyed=keyed))
                break
        if len(out) >= limit:
            break
    out.sort(key=lambda r: not r.get("keyed"))
    return out


_MARK_COVERAGE = ["codes and marks (every schedule row, legend entry and drawn tag)", "doors and windows",
                  "hardware sets", "specification sections linked to the code", "takeoff conditions on the code"]


FAMILY_WORDS = {"electrical": r"\blight(?:ing)?\b|\bluminaires?\b|\bfixture\s+type\b|\bpanel\b|\bcircuit",
                "hvac_air": r"\bair\s+devices?\b|\bdiffusers?\b|\bgrilles?\b|\bregisters?\b",
                "door_hw": r"\bdoors?\b|\bframes?\b|\bhardware\b",
                "plumbing": r"\bplumbing\b|\bwater\s+closets?\b|\blavator|\bsinks?\b|\burinals?\b",
                "floor": r"\bfloor(?:ing)?\b|\bcarpet\b|\btile\b", "ceiling": r"\bceilings?\b|\bact\b"}


def family_of(text: str) -> str:
    """The code family a question names around a mark ("light fixture type C" → electrical), or ""."""
    return next((f for f, rx in FAMILY_WORDS.items() if re.search(rx, str(text or ""), re.I)), "")


def lookup_mark(project_id: str, mark: str, *, family: str = "", project_dir: Path | None = None) -> dict:
    v = _View(_record(project_id, project_dir))
    mark = str(mark or "").strip()
    hits = _marks(v, mark)
    if family and len(hits) > 1:
        # one mark in two families (lighting type C and air device C): the family the person named decides
        fam = [e for e in hits if (e["facts"].get("family") or "") == family
               or (family == "door_hw" and e["kind"] in ("opening", "hardware_set"))]
        hits = fam or hits
    if not hits:
        views = details_titled(v, mark)
        if views:
            # a mark no schedule or tag defines, titled by a detail ("SIGN TYPE A", "TS-1 TRANSITION STRIP"): the
            # detail's printed callouts are its definition
            # and the schedule rows printed with that key (a wall type schedule the record keeps no code for)
            keyed, seen_rows = [], set()
            for r in _kind(v, "row"):
                if r["facts"].get("key") and same_mark(r["facts"]["key"], re.sub(r"^\s*(?:type|mark|code|tag)\s+", "", mark,
                                                                                  flags=re.I)):
                    rv = _row_view(v, r["id"])
                    sig = (rv["schedule"], tuple(sorted(rv["cells"].items())))
                    if sig not in seen_rows:        # one row read twice (a schedule printed or read twice) is one row
                        seen_rows.add(sig)
                        keyed.append(rv)
            keyed = keyed[:3]
            return {"status": "ok", "query": mark, "looked_in": _MARK_COVERAGE, **_state(v),
                    "matches": [{"id": "", "kind": "detail", "mark": mark, "family": "", "aliases": [], "schedule_rows": keyed,
                                 "legend_entries": [], "specification": [], "spec_clauses_naming_it": [], "rooms": [],
                                 "drawn_on_sheets": sorted({d["sheet"] for d in views}), "drawn_total": None,
                                 "conditions": [], "conflicts": [], "unresolved": [], "status": "ok", "details": views}],
                    "sources": [d["source"] for d in views if d.get("source")]}
        from .marks import mark_core
        named = rows_naming(v, mark_core(mark)) if re.search(r"\d", mark) and re.search(r"[A-Z]", mark, re.I) else []
        if named:
            # no code of the record carries it, but schedule rows print it: a row keyed by several marks ("WC-1LA
            # WC-1RA WC-1R"), its lettered variants, or another schedule's row naming it: those rows, said as such
            keyed = [r for r in named if r.get("keyed")]
            where = ", ".join(sorted({f"{r.get('schedule')} ({r.get('sheet')})" for r in named}))
            say = (f"{mark} is printed in {len(keyed)} schedule row(s) keyed by it or its lettered variants ({where})."
                   if keyed else f"No schedule row is keyed {mark}; {len(named)} row(s) of other schedules print it ({where}).")
            out = {"status": "ok" if keyed else "partial", "query": mark, "matches": [], "named_in_rows": named, "say": say,
                   **({} if keyed else {"missing": [say]}),
                   "sources": [r["source"] for r in named if r.get("source")][:MAX_ITEMS],
                   "looked_in": _MARK_COVERAGE, **_state(v)}
            return _with_relevant(out, [page(v, r["source"]["sheet_id"], [r["source"].get("bbox_norm")], f"{mark} is printed here")
                                        for r in named[:2] if (r.get("source") or {}).get("sheet_id")])
        sugg = api.search(project_id, mark, kinds=list(_MARK_KINDS), limit=8, project_dir=project_dir)["results"]
        near = [{"code": e["label"], "how": h} for e in _kind(v, "code")
                for h in [resolve.near_key(mark, e["key"].split("@")[0])] if h][:6]
        out = {**_not_in_record("Mark", mark, _MARK_COVERAGE, [s["label"] for s in sugg] + [n["code"] for n in near]),
               "near_keys": near, "looked_in": _MARK_COVERAGE, **_state(v)}
        return out
    answers, sources, status = [], [], "ok"
    for e in hits[:4]:
        eid = e["id"]
        defs = [lk for lk in v.outs(eid, "defined_by")]
        rows = [_row_view(v, lk["to"]) for lk in defs if v.E.get(lk["to"], {}).get("kind") == "row" and lk["method"] != "near_key"]
        legends = [_legend_view(v, lk["to"]) for lk in defs if v.E.get(lk["to"], {}).get("kind") == "legend" and lk["method"] != "near_key"]
        near = [v.label(lk["to"]) for lk in defs if lk["method"] == "near_key"]
        specs = [_spec_view(v, lk["to"], e["key"].split("@")[0]) for lk in v.outs(eid, "specified_in", "spec")]
        clauses = [{"section": (v.E.get(c["spec"]) or {}).get("facts", {}).get("number"), "text": c["text"][:240]}
                   for c in (e["facts"].get("spec_clauses") or [])[:4]]
        rooms = [{"room": v.label(lk["to"]), "how": _method_word(lk), "confidence": lk["confidence"],
                  "source": v.src(lk.get("source"), text=False)} for lk in v.outs(eid, "located_in", "room")][:MAX_ITEMS]
        conditions = []
        for lk in v.ins(eid, "for_code", "condition"):
            cond = v.E[lk["from"]]
            qty = [v.E[q["to"]]["facts"] for q in v.outs(cond["id"], "measured_as") if q["to"] in v.E]
            conditions.append({"condition": cond["label"], "trade": cond["facts"].get("trade"),
                               "quantities": [{"value": q.get("value"), "unit": q.get("unit"), "status": q.get("status")}
                                              for q in qty][:8]})
        known = {c["condition"] for c in conditions}
        conditions += [c for c in canvas_conditions(project_id, project_dir, [e["label"], *(e["facts"].get("aliases") or [])])
                       if c["condition"] not in known]
        hw = []
        if e["kind"] == "opening":
            hw = [v.label(lk["to"]) for lk in v.outs(eid, "hardware")]
        item = {"id": eid, "kind": e["kind"], "mark": e["label"], "family": e["facts"].get("family") or e["facts"].get("type"),
                "aliases": e["facts"].get("aliases") or [], "schedule_rows": rows, "legend_entries": legends,
                "specification": specs, "spec_clauses_naming_it": clauses, "rooms": rooms,
                "drawn_on_sheets": v.sheets(eid), "drawn_total": e["facts"].get("drawn_tags_total"),
                "conditions": conditions, "conflicts": v.conflicts(eid), "unresolved": v.unresolved(eid),
                "status": e["status"]}
        item.update(drawn_view_facts(e))    # the titled views its tags are drawn in; tags in no titled view
        views = mark_details(v, eid)
        if views:
            item["details"] = views         # the details that define it (its title) or name it in a callout
        general = []
        for lk in defs:
            row = v.E.get(lk["to"]) or {}
            if row.get("kind") != "row" or lk["method"] == "near_key" or v.outs(lk["to"], "keyed_to", "note"):
                continue
            sf = (v.E.get(row["facts"].get("schedule") or "") or {}).get("facts") or {}
            if sf.get("notes") and not any(g["schedule"] == sf.get("title") for g in general):
                # the schedule's numbered notes, printed under it; the row names none of them, so they apply as printed
                general.append({"schedule": sf.get("title"), "sheet": sf.get("sheet_number"),
                                "notes": dict(list(sf["notes"].items())[:10])})
        if general:
            item["schedule_notes"] = general
        if e["facts"].get("drawing_products"):
            # what a finish legend / material list or a basis-of-design callout prints for this code
            raw = {(r.get("text"), r.get("sheet")): r for r in ((((v.r.get("parts") or {}).get("plans") or {}).get("sheet_specs")
                                                                  or {}).get("drawing_products") or []) if r.get("pairing")}
            item["named_on_drawings"] = [{"text": p["text"], "heading": p.get("heading") or "",
                                          # a line printed between two legend blocks is left unpaired, said, never guessed
                                          **({"pairing": "unresolved", "unpaired_lines": raw[k].get("unpaired_lines")}
                                             if (k := (p["text"], (p.get("source") or {}).get("sheet_id"))) in raw else {}),
                                          **({"item_type": p["item_type"]} if p.get("item_type") else {}),
                                          "basis_of_design": bool(p.get("basis_of_design")), "source": v.src(p.get("source"))}
                                         for p in e["facts"]["drawing_products"]]
        if hw:
            item["hardware_sets"] = hw
        if e["kind"] == "hardware_set":
            # the set both ways: every opening the door schedule's hardware column gives it, and every item of the set
            # with its maker (the hardware schedule's rows, else the hardware section's products)
            doors = []
            for lk in v.ins(eid, "hardware", "opening"):
                d = v.E[lk["from"]]
                drow = next((_row_view(v, x["to"]) for x in v.outs(d["id"], "defined_by", "row")), None)
                doors.append({"door": d["label"], "row": drow, "source": v.src(lk.get("source"), text=False)})
            item["openings"] = sorted(doors, key=lambda x: x["door"])[:60]
            item["set_items"] = [{k: x[k] for k in x if k != "row"} for x in e["facts"].get("items") or []]
            if e["facts"].get("section_products"):
                item["section_products"] = e["facts"]["section_products"]
            clause = next(((lk.get("source") or {}).get("text") for lk in v.outs(eid, "hardware", "spec")), None)
            if clause:
                item["spec_text"] = str(clause)[:600]
            hw_specs = [_spec_view(v, lk["to"]) for lk in v.outs(eid, "hardware", "spec")]
            item["specification"] += [x for x in hw_specs if x not in item["specification"]]
        if near:
            item["near_keys_unconfirmed"] = near
        twins = near_keys(v, eid)
        if twins:
            item["near_keys"] = twins
        variants = _variants(v, e)
        if variants:
            item["variants"] = variants
        alts = alternates_for(v, [e["label"]] + [w for r in rows for w in _MATERIAL_WORDS.findall(" ".join(
            str(x) for x in r["cells"].values()).upper())][:4])
        if alts:
            item["alternates"] = alts       # beside the base bid the schedule gives it, never in place of it
        if e["facts"].get("homonyms"):
            item["homonyms"] = [v.label(h) for h in e["facts"]["homonyms"]]
        if e["facts"].get("plan_callouts_unplaced"):
            item["plan_callouts_not_placed_in_a_room"] = e["facts"]["plan_callouts_unplaced"]
        fam = e["facts"].get("mark_family")
        if fam:
            # the same item marked by each discipline's schedules: what each defines and draws, and where they differ
            # the probable equivalent's own rows (architectural LAV-1 ↔ plumbing L-1: the trim, flow rate and maker the
            # plumbing schedule prints), shown beside this mark's, said as an unconfirmed equivalent, never merged
            eq_rows = []
            for eq in fam.get("equivalents") or []:
                if canonical(eq.get("mark")) != canonical(e["label"]):
                    continue
                for other in eq.get("probable") or []:
                    for h in _marks(v, other)[:1]:
                        eq_rows += [_row_brief(v, r, mark=h["label"], equivalent_in=eq.get("in"))
                                    for r in _defining_rows(v, h["id"])[:2]]
            if eq_rows:
                item["probable_equivalent_rows"] = eq_rows[:4]
            item["cross_discipline"] = {"disciplines": fam.get("disciplines"), "probable_equivalents": fam.get("equivalents"),
                                        "drawn_but_undefined": fam.get("used_undefined"),
                                        "defined_not_drawn": fam.get("defined_not_drawn"),
                                        "mismatches": mark_mismatches(v, [eid])}
        if e["facts"].get("same_mark_in"):
            item["same_mark_in"] = [{"mark": v.label(x), "family": (v.E.get(x) or {}).get("facts", {}).get("family")}
                                    for x in e["facts"]["same_mark_in"]]
        if e["kind"] == "code":
            # every schedule's rows for this mark, which row supplies which field, and the marks its rows name
            union = mark_union(v, e)
            item["all_schedules"] = union
            others = [r for r in union["rows"] if r["id"] not in {lk["to"] for lk in defs}]
            if others:
                item["same_item_rows"] = others
            for r in union.get("named_in") or []:
                sources.append(r.get("source"))
        if not rows and not legends and e["kind"] == "code":
            # a mark drawn on the plans that no row is keyed by alone: the rows printing it (a row keyed by several
            # marks, its lettered variants, another schedule's MARK column), before "no schedule defines it"
            from .marks import mark_core
            named = rows_naming(v, mark_core(e["label"]))
            if named:
                item["named_in_rows"] = named
                sources += [r["source"] for r in named if r.get("source")]
        answers.append(item)
        sources += [r["source"] for r in rows if r.get("source")] + [lg["source"] for lg in legends if lg.get("source")]
        sources += [s["source"] for s in specs if s.get("source")]
        if not rows and not legends and not item.get("named_on_drawings") and not any(
                d.get("defines") for d in item.get("details") or []) and not any(
                r.get("keyed") for r in item.get("named_in_rows") or []):
            status = "partial"
        if item["conflicts"] or near:
            status = "partial"
    union_rows = {a["id"]: {r["id"] for r in (a.get("all_schedules") or {}).get("rows") or []} for a in answers}

    def joined(h):
        # the other hits are the same item: marked alike on another discipline's schedule, or gathered into its rows
        return all(x["id"] in set(h["facts"].get("same_mark_in") or [])
                   or set(_defining_rows(v, x["id"])) <= union_rows.get(h["id"], set()) for x in hits[:4] if x["id"] != h["id"])
    if len(hits) > 1 and len({h["kind"] for h in hits}) == 1 and all("@" in h["id"] for h in hits) and not all(
            joined(h) for h in hits[:4]):
        # one mark, two families (lighting type A and air device A): the person says which; one item two
        # disciplines' schedules both mark alike (WC-1 on the architectural and the plumbing schedule) is answered
        status = "partial"
    elif len(answers) > 1 and all(a["kind"] == "code" for a in answers) and len(
            {canonical(a["id"][5:].split("@")[0]) for a in answers}) == 1 and all(
            set(_defining_rows(v, x["id"])) <= union_rows.get(h["id"], set()) for h in hits[:4] for x in hits[:4]):
        # one item two disciplines' schedules both mark alike: one answer carrying every schedule's rows, each row
        # with its schedule and discipline, and every entity's conflicts and drawings
        first, rest = answers[0], answers[1:]
        first["same_item_marks"] = [{"id": a["id"], "family": a["family"]} for a in rest]
        for a in rest:
            first["conflicts"] += [c for c in a["conflicts"] if c not in first["conflicts"]]
            first["drawn_on_sheets"] += [s for s in a["drawn_on_sheets"] if s not in first["drawn_on_sheets"]]
            first["rooms"] += [r for r in a["rooms"] if r not in first["rooms"]][:MAX_ITEMS]
            first["specification"] += [s for s in a["specification"] if s not in first["specification"]]
            first["unresolved"] += [u for u in a["unresolved"] if u not in first["unresolved"]]
        answers = [first]
    out = {"status": status, "query": mark, "matches": answers, "sources": [s for s in sources if s][:MAX_ITEMS],
           "looked_in": _MARK_COVERAGE, **_state(v)}
    mism = [m for a in answers for m in (a.get("cross_discipline") or {}).get("mismatches") or []]
    if mism:
        out["mark_mismatches"] = mism
    if status == "partial":
        out["missing"] = _mark_missing(answers)
        pages = []
        for a in answers:
            for src in [r["source"] for r in a["schedule_rows"]] + [lg["source"] for lg in a["legend_entries"]]:
                if src and src.get("sheet_id"):
                    pages.append(page(v, src["sheet_id"], [src.get("bbox_norm")], f"{a['mark']} is defined here"))
            for src in ((v.E.get(a["id"]) or {}).get("sources") or [])[:2]:
                if src.get("sheet_id") and not any(p["sheet_id"] == src["sheet_id"] for p in pages):
                    pages.append(page(v, src["sheet_id"], [src.get("bbox_norm")], f"{a['mark']} is printed here"))
        _with_relevant(out, pages)
    return out


def _detail_view(v: _View, e: dict, mark_key: str = "", defines: bool = False) -> dict:
    """A detail / assembly as a mark's evidence: its ref and title, and its printed callouts (only those naming the
    mark when it is merely named in a callout), each with its source."""
    f = e["facts"]
    calls = f.get("callouts") or []
    if mark_key and not defines:
        rx = re.compile(r"(?<![A-Z0-9])" + mark_pattern(mark_key) + r"(?![A-Z0-9])")
        calls = [c for c in calls if rx.search(str(c.get("text") or "").upper())] or calls[:3]
    return {"ref": f.get("ref"), "title": f.get("title"), "sheet": f.get("sheet_number") or v.number.get(f.get("sheet") or "", ""),
            "defines": defines,
            "callouts": [{"text": c["text"], "source": v.src({"sheet_id": f.get("sheet"), "bbox_norm": c.get("bbox")}, text=False)}
                         for c in calls[:20]],
            "source": v.src((e.get("sources") or [None])[0], text=False)}


def mark_pattern(key: str) -> str:
    """A regex for a mark printed with a hyphen, a space or no separator between its letters and digits (EUH-1, EUH 1,
    EUH1), never across a further number (A-1-1 is not A1)."""
    k = canonical(key)
    m = re.fullmatch(r"([A-Z]+)(\d+)([A-Z]*)", k)
    if not m:
        return re.escape(k)
    return re.escape(m.group(1)) + r"[\s.‐-—-]?" + m.group(2) + (r"[\s-]?" + re.escape(m.group(3)) if m.group(3) else "") \
        + r"(?![\s.‐-—-]?\d)"


def mark_details(v: _View, eid: str) -> list[dict]:
    """The details whose title defines a code (code → defined_by → detail) and those whose callouts name it."""
    key = canonical(eid.partition(":")[2].split("@")[0])
    out, seen = [], set()
    for lk in v.outs(eid, "defined_by"):
        d = v.E.get(lk["to"]) or {}
        if d.get("kind") in ("detail", "assembly") and d["id"] not in seen:
            seen.add(d["id"])
            out.append(_detail_view(v, d, key, defines=True))
    for lk in v.ins(eid, "references"):
        d = v.E.get(lk["from"]) or {}
        if d.get("kind") in ("detail", "assembly") and d["id"] not in seen:
            seen.add(d["id"])
            out.append(_detail_view(v, d, key))
    return out[:8]


def details_titled(v: _View, mark: str) -> list[dict]:
    """Details whose printed title names a mark that no schedule, legend or tag carries: "SIGN TYPE 'A'", "TYPE A
    SIGN", "TS-1 TRANSITION STRIP"."""
    m = re.sub(r"^\s*(?:type|mark|code|tag)\s+", "", str(mark or ""), flags=re.I).strip().upper()
    if not m or len(m) > 8:
        return []
    k = mark_pattern(m)
    if re.fullmatch(r"[A-Z]{1,2}|\d{1,2}[A-Z]?", m):
        rx = re.compile(r"\bTYPES?\s+['\"]?" + re.escape(m) + r"['\"]?(?![A-Z0-9])|(?<![A-Z0-9])['\"]?" + re.escape(m)
                        + r"['\"]?\s+TYPE\b")
    else:
        rx = re.compile(r"(?<![A-Z0-9-])" + k + r"(?![A-Z0-9])")
    return [_detail_view(v, e, canonical(m), defines=True) for e in _kind(v, "detail") + _kind(v, "assembly")
            if rx.search(str(e["facts"].get("title") or "").upper())
            or (re.search(r"[A-Z]", m) and re.search(r"\d", m) and same_mark(e["facts"].get("detail"), m))][:6]


def details_about(v: _View, rx, query: str = "") -> list[dict]:
    """Details whose title names an item type (SIGN: "ROOM NAME AND NUMBER SIGN", "EXIT SIGN"), with the detail a
    mark in the question numbers first (S-02)."""
    marks = [t for t in re.findall(r"(?<![\w-])([A-Z]{1,3}-?\d{1,3}[A-Z]?)(?![\w-])", str(query or "").upper())]
    out, seen = [], set()
    for mk in marks:
        for d in details_titled(v, mk):
            if d["ref"] not in seen:
                seen.add(d["ref"])
                out.append(d)
    for e in _kind(v, "detail") + _kind(v, "assembly"):
        f = e["facts"]
        if f.get("ref") not in seen and rx.search(str(f.get("title") or "")):
            seen.add(f.get("ref"))
            out.append(_detail_view(v, e, defines=True))
    # then the details whose own callouts name the item (a stone threshold called out in a door sill detail), each
    # with only those callouts
    for e in _kind(v, "detail") + _kind(v, "assembly"):
        f = e["facts"]
        hits = [c for c in f.get("callouts") or [] if rx.search(str(c.get("text") or ""))]
        if f.get("ref") in seen or not hits:
            continue
        seen.add(f.get("ref"))
        d = _detail_view(v, e)
        d["callouts"] = [{"text": c["text"], "source": v.src({"sheet_id": f.get("sheet"), "bbox_norm": c.get("bbox")}, text=False)}
                         for c in hits[:8]]
        d["named_in_callouts"] = True
        out.append(d)
    return out[:12]


def _mark_missing(answers) -> list[str]:
    out = []
    for a in answers:
        if not a["schedule_rows"] and not a["legend_entries"] and not any(d.get("defines") for d in a.get("details") or []) \
                and not any(r.get("keyed") for r in a.get("named_in_rows") or []):
            out.append(f"{a['mark']}: no schedule row, legend or detail defines it")
        if a.get("near_keys_unconfirmed"):
            out.append(f"{a['mark']}: one letter from {', '.join(a['near_keys_unconfirmed'])} (unconfirmed)")
        for c in a["conflicts"]:
            out.append(f"{a['mark']}: the documents disagree on {c['field']}")
    if len(answers) > 1:
        out.append("more than one entity carries this mark: " + ", ".join(f"{a['mark']} ({a['family']})" for a in answers))
    return out


# ── room_facts ──────────────────────────────────────────────────────────────

_HEIGHT_COL = re.compile(r"\bHEIGHT\b|\bHT\.?\b|\bCLG\.? HT\b", re.I)
_CEIL_COL = re.compile(r"\bCEIL\w*\b|\bCLG\b", re.I)
_REMARK_COL = re.compile(r"\bREMARKS?\b|\bNOTES?\b|\bCOMMENTS?\b", re.I)


_DIRECTIONS = {"N": "north", "NORTH": "north", "E": "east", "EAST": "east", "S": "south", "SOUTH": "south",
               "W": "west", "WEST": "west"}
_CODE_SHAPE = re.compile(r"^[A-Z]{1,5}-?\d{1,3}[A-Z]?$")


def finish_role(column: str) -> str:
    """What a room finish schedule column holds, by its header (a multi-row header reads "WALLS NORTH", "WALL N",
    "CLG HT"): number, name, floor, base, wall, wall north/east/south/west, wainscot, ceiling, ceiling height,
    remarks, or other."""
    c = " ".join(str(column or "").upper().replace(".", " ").split())
    words = c.split()
    if re.search(r"\bHEIGHT\b|\bHT\b|\bHGT\b", c) and re.search(r"\bCEIL|\bCLG\b|^HEIGHT$|^HT$|^CLG HT", c) or c in ("HEIGHT", "HT"):
        return "ceiling height"
    if re.search(r"\bREMARKS?\b|\bNOTES?\b|\bCOMMENTS?\b", c):
        return "remarks"
    if re.search(r"\bCEIL\w*|\bCLG\b|\bACT\b", c):
        return "ceiling"
    if re.search(r"\bWAINSCOT", c):
        return "wainscot"
    if re.search(r"\bBASE\b", c):
        return "base"
    if re.search(r"\bFLOOR\b|\bFLR\b|\bFLOORING\b", c):
        return "floor"
    direction = next((_DIRECTIONS[w] for w in words if w in _DIRECTIONS), "")
    if direction and (re.search(r"\bWALLS?\b", c) or len(words) == 1):
        return f"wall {direction}"
    if re.search(r"\bWALLS?\b", c):
        return "wall"
    if re.search(r"\bNAME\b", c):
        return "name"
    if re.search(r"\bROOM\b|\bNO\b|\bNUMBER\b|^#$", c):
        return "number"
    return "other"


def finish_row(row: dict) -> dict:
    """A room finish schedule row with every column named for what it holds, in printed order, and a check where a
    value sits under a column that cannot hold it (a finish code under REMARKS while a wall column is blank: the row's
    cells may have shifted)."""
    cells = [(col, str(val or "").strip()) for col, val in (row.get("cells") or {}).items()]
    out = [{"column": col, "role": finish_role(col), "value": val} for col, val in cells if val]
    checks = []
    blank_finish = [col for col, val in (row.get("all_cells") or row.get("cells") or {}).items()
                    if not str(val or "").strip() and finish_role(col).startswith(("wall", "base", "floor", "ceiling"))]
    for x in out:
        if x["role"] == "remarks" and _CODE_SHAPE.match(x["value"].replace(" ", "")) and blank_finish:
            checks.append(f"{x['value']} is printed under {x['column']} while {', '.join(blank_finish[:3])} is blank: "
                          "check the row's alignment on the sheet")
    return {"schedule": row.get("schedule"), "sheet": row.get("sheet"), "columns": out, "source": row.get("source"),
            **({"checks": checks} if checks else {})}


def _rooms(v: _View, room: str) -> list[dict]:
    """The rooms ``room`` names (number, prefixed number, name, level words, range, group); see resolve.resolve_rooms."""
    return resolve.resolve_rooms(_kind(v, "room"), re.sub(r"^\s*(?:ROOM|RM\.?)\s*", "", str(room or ""), flags=re.I))["rooms"]


_ROOM_COVERAGE = ["rooms (graph room records, room finish schedule rows, plan tags; by number, name, level, range, group)",
                  "finish links (room finish schedule rows, finish plan callouts beside the tag, legend hatches)",
                  "finish callouts the record could not tie to a room (nearest rooms)", "door schedule FROM/TO columns",
                  "printed and measured areas", "scope legends on the room's sheets"]
TOPICS = ("floor", "base", "wall", "paint", "ceiling", "area", "door", "scope", "finish", "demolition")


_PRODUCT_COL = re.compile(r"\bMANUF\w*|\bMFG?R?\b|\bMAKER\b|\bBRAND\b|\bPRODUCT\b|\bSTYLE\b|\bLINE\b|\bSERIES\b|\bMODEL\b|"
                          r"\bPATTERN\b|\bCOLOU?R\b|\bSIZE\b|\bFINISH\b|\bTEXTURE\b|\bSHEEN\b|\bTYPE\b|\bDESCRIPTION\b|"
                          r"\bMATERIAL\b|\bCOLLECTION\b|\bNAME\b|\bTHICK\w*\b|\bGAUGE\b", re.I)


def product_text(cells: dict) -> str:
    """What a finish / material schedule row prints about its product: every maker, product, style, colour, size and
    finish cell in printed order (not only the first three), else the first cells after the code."""
    vals = list(cells.items())
    got = [str(x) for c, x in vals[1:] if str(x or "").strip() and _PRODUCT_COL.search(str(c))]
    if not got:
        got = [str(x) for _, x in vals[1:4] if str(x or "").strip()]
    return " · ".join(got)


def _one_room(v: _View, e: dict, topic: str = "") -> dict:
    eid, f = e["id"], e["facts"]
    finishes = defaultdict(list)
    twins = []
    for lk in v.ins(eid, "located_in", "code"):
        code = v.E[lk["from"]]
        rows = [_row_view(v, d["to"]) for d in v.outs(code["id"], "defined_by", "row") if d["method"] != "near_key"][:1]
        legend = [_legend_view(v, d["to"]) for d in v.outs(code["id"], "defined_by", "legend")][:1]
        what = (product_text(rows[0]["cells"]) if rows else "") or (legend[0]["description"] if legend else "")
        item = {"code": code["label"], "what": " · ".join(x.strip() for x in what.splitlines() if x.strip())[:300],
                "how": _method_word(lk), "confidence": lk["confidence"],
                "source": v.src(lk.get("source"), text=lk["method"] == "printed_reference")}
        variant = (lk.get("source") or {}).get("printed_as")
        if variant and printed(variant) != printed(code["label"]):
            # the plan tag spells the code one letter off its list (EXP-P on the plan, EX-P in the legend): both said
            item["printed_as"] = variant
            item["spelling"] = f"printed {variant} on the plan, {code['label']} in the legend"
        prods = [p for p in code["facts"].get("drawing_products") or [] if canonical(p["text"])[:40] not in canonical(what)]
        if prods:
            # the product and colour a finish legend / material list prints for the code (product_match)
            item["products"] = [{"text": p["text"], "source": v.src(p.get("source"), text=False)} for p in prods[:3]]
        finishes[code["facts"].get("family") or "other"].append(item)
        twins += [{**t, "of": code["label"]} for t in near_keys(v, code["id"]) if t["code"] not in [x.get("code") for x in twins]]
    rows = [_row_view(v, lk["to"]) for lk in v.outs(eid, "defined_by", "row")]
    ceiling = {}
    for r in rows:
        for col, val in r["cells"].items():
            if _HEIGHT_COL.search(col):
                ceiling["height"] = {"value": val, "column": col, "source": r["source"]}
            elif _CEIL_COL.search(col):
                ceiling["finish"] = {"value": val, "column": col, "source": r["source"]}
    if finishes.get("ceiling"):
        ceiling["codes"] = finishes["ceiling"]
    doors = [{"door": v.label(lk["from"]), "how": _method_word(lk), "source": v.src(lk.get("source"))}
             for lk in v.ins(eid, "located_in", "opening")]
    same = v.E.get(f"opening:{e['key'].split('@')[0]}")
    if same and not any(d["door"] == same["label"] for d in doors):
        doors.append({"door": same["label"], "how": "the door schedule numbers a door with this room's number "
                      "(not linked by a FROM/TO column)", "source": v.src((same.get("sources") or [None])[0])})
    notes = [{"column": col, "text": val} for r in rows for col, val in r["cells"].items() if _REMARK_COL.search(col)]
    area = {"printed": f.get("area_printed"), "measured": f.get("measured_area")}
    if area["printed"]:
        area["printed"] = {**{k: val for k, val in area["printed"].items() if k != "sheet_rank"},
                           "source": v.src(area["printed"].get("source"))}
        others = [x for x in f.get("area_printed_all") or [] if (x.get("source") or {}).get("sheet_id")
                  != ((f.get("area_printed") or {}).get("source") or {}).get("sheet_id")]
        if others:
            # the same room's area printed on other sheets: kept, a different value said plainly
            area["printed"]["also_printed_on"] = [{"value": x["value"], "sheet": v.number.get(x["source"]["sheet_id"],
                                                                                                x["source"]["sheet_id"]),
                                                    "differs": x["value"] != area["printed"]["value"]} for x in others][:6]
    if area["measured"]:
        area["measured"] = {k: area["measured"][k] for k in ("value", "unit", "sheets", "method") if k in area["measured"]}
    out = {"status": "ok", "room": {"id": eid, "number": f.get("number"), "name": f.get("name"),
                                    "level": f.get("level"), "levels": f.get("levels") or [], "building": f.get("building")},
           "finishes": dict(finishes), "room_finish_schedule": rows, "area": area, "doors": doors, "ceiling": ceiling,
           # every column of the room's finish row, each named for what it holds (floor, base, each wall, ceiling,
           # ceiling height, remarks), so nothing a column prints is dropped or read under another column
           "finish_rows": [finish_row(r) for r in rows if r.get("schedule_kind") == "room_finish" or len(rows) == 1][:3],
           "notes": notes, "sheets": v.sheets(eid), "conflicts": v.conflicts(eid), "unresolved": v.unresolved(eid),
           "sources": [s for s in [*(r["source"] for r in rows), *(x["source"] for xs in finishes.values() for x in xs)] if s][:MAX_ITEMS]}
    if twins:
        out["near_keys"] = twins[:6]
    tied = room_notes(v, eid)
    if tied:
        # keynotes drawn in the room and notes that name it (a demolition keynote: remove the floor and sleepers)
        out["notes_tied"] = tied
    labels = printed_in_room(v, e)
    if labels:
        # item labels a plan prints in the room (equipment, casework, specialties, unplaced code tags), each with how
        # it was placed: inside the room's outline, or only nearest its tag (walls not traced: a lead to check)
        out["printed_in_room"] = labels
        out["printed_in_room_note"] = PRINTED_IN_ROOM_NOTE
    if topic == "demolition" and not any(n.get("demolition") for n in tied):
        out.setdefault("missing_extra", []).append("no demolition note or keynote is tied to this room")
    alts = alternates_for(v, [x["code"] for xs in finishes.values() for x in xs]
                          + [w for xs in finishes.values() for x in xs for w in _MATERIAL_WORDS.findall(str(x.get("what") or "").upper())]
                          + [str(f.get("name") or ""), str(f.get("number") or "")])
    if alts:
        # the base bid is the finish linked above; an add / deduct alternate that names it (or the room) is carried
        # beside it, never in place of it
        out["alternates"] = alts
        out["base_bid_note"] = ("the finishes listed are the base bid as the drawings assign them; the alternates "
                                "describe priced options, not a different base bid")
    nearby = unplaced_callouts(v, eid)
    if nearby:
        out["unplaced_callouts_nearby"] = nearby
        for c in nearby:
            for label in c["codes"]:
                for code in _marks(v, label)[:1]:
                    twins += [{**t, "of": code["label"]} for t in near_keys(v, code["id"])
                              if t["code"] not in [x.get("code") for x in twins]]
        if twins:
            out["near_keys"] = twins[:8]
    if topic == "scope" or (not finishes and topic in ("", "floor", "finish")):
        keys = scope_keys(v, [s for s in e.get("sheet_ids") or [] if _topic_rank(v, s, topic or "floor") < 4])
        if keys:
            out["scope_keys_on_its_sheets"] = keys
    missing = []
    if topic in ("", "floor", "finish", "scope") and not finishes.get("floor") and not finishes.get("other"):
        missing.append("no floor finish is linked to this room")
    elif topic in ("base", "wall", "paint") and not finishes.get(topic) and not finishes.get("other"):
        missing.append(f"no {topic} finish is linked to this room")
    if topic == "ceiling" and not ceiling:
        missing.append("no ceiling type or height is linked to this room")
    if topic == "area" and not (area.get("printed") or area.get("measured")):
        missing.append("no printed or measured area for this room")
    if topic == "door" and not doors:
        missing.append("no door is linked to this room")
    excluded = [{"scope_key": v.label(lk["from"]), "how": _method_word(lk), "confidence": lk["confidence"],
                 "source": v.src(lk.get("source"))} for lk in v.ins(eid, "excludes", "scope_key")]
    if excluded:
        out["excluded_by_scope_hatch"] = excluded
    elif topic == "scope":
        missing.append("no scope hatch is tied to this room: the finish plan shows whether this room is hatched")
    has_room_schedule = any(e2["facts"].get("kind") == "room_finish" for e2 in _kind(v, "schedule"))
    if not rows and has_room_schedule and topic in ("", "floor", "base", "wall", "paint", "ceiling", "finish"):
        missing.append("the room finish schedule has no row for this room")
    if f.get("numbered_elsewhere"):
        # the same room printed with another number on other sheets (life safety plan, finish schedule, code sheet):
        # each number with its sheets, reported as the documents print it, never a question back
        mine = sorted({s for s in v.sheets(eid)})
        out["numbered_elsewhere"] = [{"number": x["number"], "room": v.label(x["room"]) if x.get("room") else "",
                                      "sheets": x.get("sheets") or [], **({"schedule": x["schedule"]} if x.get("schedule") else {})}
                                     for x in f["numbered_elsewhere"]]
        missing.append(f"the documents number this room differently: {f.get('number') or e['key']} on "
                       f"{', '.join(mine) or 'its schedule'}; " + "; ".join(
                           f"{x['number']} on {', '.join(x['sheets']) or 'its schedule'}" for x in out["numbered_elsewhere"]))
    if f.get("named_elsewhere"):
        # another sheet's room table prints this number with another room's name
        out["named_elsewhere"] = f["named_elsewhere"]
        missing.append(f"{f.get('number') or e['key']} is named differently elsewhere: " + "; ".join(
            f"{x['name']} in the {x['schedule']} ({x['sheet']})" for x in f["named_elsewhere"]))
    other = [c["field"] for c in out["conflicts"] if (c["field"] != "number" or not f.get("numbered_elsewhere"))
             and (c["field"] != "name" or not f.get("named_elsewhere"))]
    if other:
        missing.append("the documents disagree: " + ", ".join(other))
    missing += out.pop("missing_extra", [])
    if missing:
        out["status"], out["missing"] = "partial", missing
    return out


MAX_PRINTED_IN_ROOM = 20
PRINTED_IN_ROOM_NOTE = ("labels printed in the room on its plans. 'room outline': inside the room's traced walls or "
                        "measured outline. 'nearest room tag (walls not traced)': only printed nearest this room's tag, a "
                        "lead to check on the plan, not verified containment. Labels no rule could place are left out, so "
                        "an item missing here may still be drawn in the room.")


def printed_in_room(v: _View, e: dict, words=None) -> list[dict]:
    """The labels a plan prints in a room (derive._printed_in_rooms): [{text, sheet, bbox, method, confidence}], room
    outline placements first; with ``words``, the labels naming any of them first (each marked names_item)."""
    out = []
    for it in (e.get("facts") or {}).get("printed_in_room") or []:
        x = {"text": it["text"], "sheet": v.number.get(it.get("sheet_id") or "", it.get("sheet_id")),
             "sheet_id": it.get("sheet_id"), "bbox": it.get("bbox"), "method": it.get("method"),
             "confidence": it.get("confidence")}
        if it.get("kind") == "code tag":
            x["code_tag"] = True
        if it.get("also_on"):
            x["also_on"] = [v.number.get(s, s) for s in it["also_on"]][:8]
        if words:
            up = str(it["text"]).upper()
            x["names_item"] = any(re.search(r"(?<![A-Z])" + re.escape(str(w).upper()[:5]), up) for w in words)
        out.append(x)
    if words:
        out.sort(key=lambda x: not x["names_item"])
    return out[:MAX_PRINTED_IN_ROOM]


def room_notes(v: _View, eid: str) -> list[dict]:
    """The notes and keynotes tied to a room (a keynote tag drawn in it, a note naming its number), word for word with
    their sheet and how they were tied; demolition notes marked."""
    out = []
    for lk in v.ins(eid, "located_in", "note"):
        n = v.E[lk["from"]]
        nf = n["facts"]
        out.append({"note": n["label"], "number": nf.get("key") or "", "text": " ".join(str(nf.get("text") or "").split()),
                    "heading": nf.get("heading") or "", "demolition": bool(nf.get("demolition")),
                    "how": ("its keynote tag is printed nearest this room's tag" if lk["method"] == "same_sheet_position"
                            else "the note names this room"),
                    "confidence": lk["confidence"], "sheet": v.number.get((lk.get("source") or {}).get("sheet_id") or "", ""),
                    "source": v.src(lk.get("source"), text=False)})
    out.sort(key=lambda x: (not x["demolition"], x["sheet"], x["number"]))
    return out[:16]


_MATERIAL_WORDS = re.compile(r"\b(CARPET(?:\s+TILE)?|LVT|VCT|LUXURY\s+VINYL|VINYL|RUBBER|EPOXY|TERRAZZO|PORCELAIN|CERAMIC|"
                             r"QUARRY|SEALED\s+CONCRETE|POLISHED\s+CONCRETE|WOOD|LAMINATE|ACOUSTICAL|GYPSUM|PAINT|WALLCOVERING|FRP|"
                             r"TILE|RESILIENT|SHEET\s+VINYL)\b")


def alternates_for(v: _View, tokens) -> list[dict]:
    """The set's printed bid alternates (facts: ADD / DEDUCT ALTERNATE n) whose description names any of `tokens`
    (a finish code, a material word, a room name or number)."""
    block = ((v.r.get("parts") or {}).get("plans") or {}).get("facts") or {}
    toks = {t.upper().strip() for t in tokens if t and len(t.strip()) >= 3}
    out, seen = [], set()
    for f in block.get("facts") or []:
        if f.get("topic") != "alternate":
            continue
        desc = str(f.get("description") or f.get("value") or "").upper()
        spaced = desc.count(" ") * 12 >= len(desc)
        # printed without spaces ("LVT1FLOORINGINOFFICES"): a code or room number by its letters and digits instead
        hit = [t for t in toks if (re.search(r"(?<![A-Z0-9])" + re.escape(t) + r"(?![A-Z0-9])", desc) if spaced else
                                   len(canonical(t)) >= 3 and canonical(t) in canonical(desc))]
        if not hit or canonical(desc) in seen:
            continue
        seen.add(canonical(desc))
        out.append({"alternate": f.get("qualifier"), "description": str(f.get("description") or f.get("value"))[:300],
                    "names": hit[:4], "sheet": f.get("sheet_no"), "sheet_id": f.get("sheet_id"),
                    "bbox_norm": f.get("bbox_norm")})
    return out[:6]


def _finish_sets(rooms: list[dict]) -> list[dict]:
    """Rooms grouped by the finishes linked to them ("A206, A207, A208: PTL-1 / RB-1 / CPT-2")."""
    sets = defaultdict(list)
    for r in rooms:
        combo = tuple(sorted(f"{fam}:{x['code']}" for fam, xs in (r.get("finishes") or {}).items() for x in xs))
        sets[combo].append(r["room"]["number"] or r["room"]["id"])
    return [{"finishes": [c.split(":", 1)[1] + f" ({c.split(':', 1)[0]})" for c in combo], "rooms": nums}
            for combo, nums in sorted(sets.items(), key=lambda kv: (not kv[0], -len(kv[1])))]


def _one_room_renumbered(hits: list[dict]) -> bool:
    """Every room a name matched is the same room numbered differently on other sheets (derive._room_identity)."""
    ids = {e["id"] for e in hits}
    return 1 < len(hits) <= 3 and all(ids - {e["id"]} <= {x["room"] for x in e["facts"].get("numbered_elsewhere") or []}
                                      for e in hits)


def room_facts(project_id: str, room: str, *, topic: str = "", project_dir: Path | None = None) -> dict:
    v = _View(_record(project_id, project_dir))
    topic = topic if topic in TOPICS else ""
    got = resolve.resolve_rooms(_kind(v, "room"), re.sub(r"^\s*(?:ROOM|RM\.?)\s*", "", str(room or ""), flags=re.I))
    hits = got["rooms"]
    if not hits:
        sugg = got["candidates"] or [s["label"] for s in api.search(project_id, str(room), kinds=["room"], limit=8,
                                                                     project_dir=project_dir)["results"]]
        out = {**_not_in_record("Room", str(room), _ROOM_COVERAGE, sugg), "looked_in": _ROOM_COVERAGE,
               "levels_asked": got["levels"], **_state(v)}
        return out
    if got.get("ambiguous") and _one_room_renumbered(hits):
        got = {**got, "ambiguous": False}       # one room the sheets number differently: answered, both numbers said
    if got.get("ambiguous"):
        return {"status": "partial", "query": room, "ambiguous": True,
                "candidates": [{"id": e["id"], "room": e["label"], "level": e["facts"].get("level")} for e in hits[:MAX_ITEMS]],
                "missing": ["several rooms match; ask which one (or give the number)"], "sources": [],
                "looked_in": _ROOM_COVERAGE, **_state(v)}
    if len(hits) == 1:
        out = {**_one_room(v, hits[0], topic), "query": room, "resolved_by": got["how"], "looked_in": _ROOM_COVERAGE, **_state(v)}
        if out["status"] == "partial":
            _with_relevant(out, room_pages(v, hits, topic))
        return out
    each = [_one_room(v, e, topic) for e in hits[:MAX_ITEMS]]
    missing = [f"{r['room']['number']}: {m}" for r in each for m in r.get("missing") or []]
    out = {"status": "partial" if missing else "ok", "query": room, "resolved_by": got["how"], "levels_asked": got["levels"],
           "group": True, "count": len(hits), "rooms": each, "finish_sets": _finish_sets(each),
           "conflicts": [c for r in each for c in r["conflicts"]],
           "near_keys": [t for r in each for t in r.get("near_keys") or []][:8],
           "sources": [s for r in each for s in r["sources"]][:MAX_ITEMS], "looked_in": _ROOM_COVERAGE, **_state(v)}
    if _one_room_renumbered(hits):
        out["one_room_numbered_differently"] = True
        out["say"] = (f"One room, {hits[0]['facts'].get('name')}, is numbered differently on different sheets: "
                      + "; ".join(f"{r['room']['number']} on {', '.join(r['sheets']) or 'its schedule'}" for r in each) + ".")
    if len(hits) > MAX_ITEMS:
        missing.append(f"{len(hits) - MAX_ITEMS} more rooms match; only the first {MAX_ITEMS} are listed")
    if missing:
        out["missing"] = missing[:24]
        _with_relevant(out, room_pages(v, hits, topic))
    return out


# ── finish_rooms: the rooms a finish is tied to ────────────────────────────

_FINISH_FAMILY_WORDS = (("ceiling", re.compile(r"\bCEILINGS?\b|\bCLGS?\b|\bRCP\b|\bSOFFITS?\b")),
                        ("base", re.compile(r"\bBASE(?:S|BOARDS?)?\b")),
                        ("wall", re.compile(r"\bWALLS?\b|\bWALLCOVERINGS?\b")),
                        ("floor", re.compile(r"\bFLOOR(?:S|ING)?\b")),
                        ("paint", re.compile(r"\bPAINT\b")))
_SCOPE_RX = re.compile(r"\b(ZONE|AREA|WING|BUILDING|BLDG\.?|PHASE)\s+'?([A-Z0-9]{1,3})'?(?![A-Z0-9])")
_FINISH_STOP = {"WHICH", "WHAT", "WHERE", "ROOM", "ROOMS", "SPACE", "SPACES", "HAVE", "HAS", "HAD", "WITH", "GET", "GETS",
                "RECEIVE", "RECEIVES", "THE", "ARE", "IS", "THAT", "AN", "OF", "ON", "IN", "AT", "AND", "ALL", "LIST",
                "SHOW", "ME", "DO", "DOES", "ANY", "THERE", "FOR", "FLOOR", "LEVEL", "STORY", "FIRST", "SECOND", "THIRD",
                "FOURTH", "FIFTH", "GROUND", "BASEMENT", "FINISH", "FINISHES", "FINISHED", "TYPE", "TYPES", "CODE", "CODES",
                "A", "TO", "BE", "GOT", "SHOWN", "MARKED", "TAGGED", "PLAN", "PLANS"}


def _family_asked(text: str) -> str:
    t = str(text or "").upper()
    return next((fam for fam, rx in _FINISH_FAMILY_WORDS if rx.search(t)), "")


def _finish_words(text: str, family: str) -> list[str]:
    """The words of the question that describe the finish ("exposed painted"), without its scope, levels and asks."""
    t = _SCOPE_RX.sub(" ", resolve_levels_stripped(str(text or "").upper()))
    rx = dict(_FINISH_FAMILY_WORDS).get(family)
    if rx is not None:
        t = rx.sub(" ", t)
    return [w for w in re.findall(r"[A-Z][A-Z0-9-]*", t) if w not in _FINISH_STOP and len(w) >= 2]


def resolve_levels_stripped(text: str) -> str:
    return re.sub(r"\b(?:FIRST|SECOND|THIRD|FOURTH|FIFTH|GROUND|BASEMENT|\d+(?:ST|ND|RD|TH)?)\s+(?:FLOOR|LEVEL|STOR(?:Y|EY))\b|"
                  r"\b(?:LEVEL|FLOOR)\s+\d+\b|\bL\d\b", " ", text)


def _code_desc(v: _View, code: dict) -> str:
    """What the set prints for a code: its legend / code list descriptions and its schedule rows' product cells."""
    parts = []
    for d in v.outs(code["id"], "defined_by"):
        t = v.E.get(d["to"]) or {}
        if d["method"] == "near_key":
            continue
        if t.get("kind") == "legend":
            parts.append(str((t.get("facts") or {}).get("description") or ""))
        elif t.get("kind") == "row":
            parts.append(product_text((t.get("facts") or {}).get("cells") or {}))
    parts += [str(x.get("description") or "") for x in code["facts"].get("listed_on") or []]
    return " · ".join(dict.fromkeys(" ".join(p.split()) for p in parts if p and p.strip())).upper()


def _code_names(code: dict) -> str:
    return " ".join([code["label"], *(x.get("printed", "") for x in code["facts"].get("printed_variants") or [])]).upper()


def _word_in(word: str, text: str) -> bool:
    """The asked word is printed in the text: a code-shaped word by its key, any other by its stem ("painted" in
    PAINTED, "exposed" in EXPOSED, "ceilings" in CEILING)."""
    if re.search(r"\d|-", word):
        return canonical(word) in {canonical(w) for w in re.findall(r"[A-Z0-9][A-Z0-9-]*", text)}
    stem = word[:-1] if len(word) > 4 and word.endswith("S") else word
    if len(stem) > 5:
        stem = stem[: max(5, len(stem) - 2)]
    return bool(re.search(r"(?<![A-Z])" + re.escape(stem), text))


def _scope_of(v: _View, sheet_id: str) -> str:
    e = v.E.get(f"sheet:{sheet_id}") or {}
    f = e.get("facts") or {}
    return " ".join([e.get("label") or "", f.get("title") or "", *(f.get("view_titles") or [])]).upper()


def finish_rooms(project_id: str, query: str, *, family: str = "", project_dir: Path | None = None) -> dict:
    """The rooms a finish is tied to on the plans or schedules ("which first floor zone A rooms have exposed painted
    ceilings"): the codes of the asked family whose printed descriptions carry every word asked (or that the question
    names), each room they are located in, with how, the source and any spelling the plan tag differs by, kept to the
    levels (rooms' levels) and zones / areas / buildings (the titles of the sheet the tie was read on) the question
    names. Callouts of those codes the record could not tie to a room are counted, so the list never reads as more
    complete than it is."""
    v = _View(_record(project_id, project_dir))
    q = " ".join(str(query or "").split())
    family = family or _family_asked(q)
    words = _finish_words(q, family)
    looked = [f"{family or 'finish'} codes (code lists, legends, schedule rows)", "located_in ties to rooms (plan tags, "
              "room finish schedule rows)", "room levels", "sheet titles (zones / areas)"]
    codes = [e for e in _kind(v, "code") if (not family or e["facts"].get("family") == family)]
    picked = []
    for c in codes:
        named = any(_word_in(w, _code_names(c)) for w in words if re.search(r"-|\d", w) or len(w) <= 4)
        if named or (words and all(_word_in(w, _code_desc(v, c)) for w in words)):
            picked.append(c)
    if not picked:
        sugg = [f"{c['label']} ({_code_desc(v, c)[:60]})" for c in codes[:8]]
        out = _not_in_record(f"A {family or 'finish'} described as", " ".join(words).lower() or q, looked, sugg)
        return {**out, "family": family, "words": words, "looked_in": looked, **_state(v)}
    levels = resolve.levels_named(q)
    scopes = [(m.group(1).rstrip("."), m.group(2)) for m in _SCOPE_RX.finditer(q.upper())]
    rooms, outside, seen = [], [], set()
    for c in picked:
        for lk in v.outs(c["id"], "located_in", "room"):
            room = v.E[lk["to"]]
            rf = room["facts"]
            sheet_id = (lk.get("source") or {}).get("sheet_id") or ""
            # the level of the plan the tie was read on (an elevator on every level is tied per plan), else the room's
            lv = (((v.E.get(f"sheet:{sheet_id}") or {}).get("facts") or {}).get("levels") or rf.get("levels")
                  or ([rf["level"]] if rf.get("level") else []))
            title = _scope_of(v, sheet_id) if sheet_id else ""
            why_out = ""
            if levels and not set(lv) & set(levels):
                why_out = f"level {', '.join(lv) or 'not recorded'}"
            elif scopes and not all(re.search(rf"\b{k}\s*'?{re.escape(x)}'?(?![A-Z0-9])", title) for k, x in scopes):
                why_out = f"tied on {v.number.get(sheet_id, sheet_id) or 'a sheet'} whose title names no {' '.join(scopes[0])}"
            item = {"room": rf.get("number") or room["key"], "name": rf.get("name") or "", "level": rf.get("level") or "",
                    "code": c["label"], "what": _code_desc(v, c)[:160],
                    "how": _method_word(lk), "confidence": lk["confidence"],
                    "sheet": v.number.get(sheet_id, sheet_id), "source": v.src(lk.get("source"), text=False)}
            variant = (lk.get("source") or {}).get("printed_as")
            if variant and printed(variant) != printed(c["label"]):
                item["printed_as"] = variant
                item["spelling"] = f"printed {variant} on the plan, {c['label']} in the legend"
            if (item["room"], c["id"]) in seen:
                continue
            seen.add((item["room"], c["id"]))
            (outside.append({**item, "outside": why_out}) if why_out else rooms.append(item))
    rooms.sort(key=lambda r: (r["code"], r["room"]))
    unplaced = sum(int(c["facts"].get("plan_callouts_unplaced") or 0) for c in picked)
    scope_said = " ".join([*(f"level {x}" for x in levels), *(f"{k.lower()} {x}" for k, x in scopes)])
    codes_said = ", ".join(f"{c['label']} ({_code_desc(v, c)[:60]})" for c in picked)
    if rooms:
        say = (f"{len(rooms)} room(s){' on ' + scope_said if scope_said else ''} are tied to {codes_said}: "
               + ", ".join(r["room"] for r in rooms) + ".")
    else:
        say = (f"No room{' on ' + scope_said if scope_said else ''} is tied to {codes_said} in the record"
               + (f" ({len(outside)} room(s) elsewhere are)" if outside else "") + ".")
    if unplaced:
        say += f" {unplaced} callout(s) of it on the plans are not tied to a room; check those on the sheet."
    out = {"status": "ok" if rooms else "partial", "query": q, "family": family, "words": words,
           "codes": [{"code": c["label"], "what": _code_desc(v, c)[:160],
                      "printed_variants": list(dict.fromkeys(x.get("printed") for x in c["facts"].get("printed_variants") or []))[:4],
                      "listed_on": [v.number.get(x["sheet"], x["sheet"]) for x in c["facts"].get("listed_on") or []][:8]}
                     for c in picked[:8]],
           "levels_asked": levels, "scope_asked": [" ".join(x) for x in scopes], "rooms": rooms[:60],
           "outside_scope": outside[:30], "callouts_unplaced": unplaced, "say": say,
           "sources": [r["source"] for r in rooms if r.get("source")][:MAX_ITEMS], "looked_in": looked, **_state(v)}
    if not rooms:
        out["missing"] = [f"no room in the asked scope is tied to {codes_said}"]
    return out


# ── door_facts ──────────────────────────────────────────────────────────────

_DOOR_COLS = {"type": re.compile(r"\bTYPE\b|\bDOOR TYPE\b|\bELEV\w*\b", re.I),
              "frame": re.compile(r"\bFRAME\b|\bFR\.?\b", re.I),
              "material": re.compile(r"\bMAT(?:ERIAL|L)?\b", re.I),
              "size": re.compile(r"\bSIZE\b|\bWIDTH\b|\bHEIGHT\b|\bW\b|\bH\b|\bHT\b|\bTHK\b", re.I),
              "rating": re.compile(r"\bRATING\b|\bFIRE\b|\bLABEL\b", re.I),
              "hardware": re.compile(r"\bHARDWARE\b|\bHDWR?\b|\bHW\b", re.I)}


_DOOR_COVERAGE = ["door and window schedule rows (openings; by mark, list and range)", "hardware sets and hardware schedules",
                  "specification sections naming the set", "FROM/TO columns and plan tags (rooms)"]


def door_facts(project_id: str, door: str, *, project_dir: Path | None = None) -> dict:
    v = _View(_record(project_id, project_dir))
    key = canonical(re.sub(r"^(?:DOOR|DR\.?)\s*", "", str(door or "").strip(), flags=re.I))
    e = v.E.get(f"opening:{key}")
    if e is None:
        got = resolve.resolve_doors(_kind(v, "opening"), str(door or ""))
        if len(got["doors"]) == 1:
            e = got["doors"][0]
        elif len(got["doors"]) > 1:
            each = [door_facts(project_id, d["key"], project_dir=project_dir) for d in got["doors"][:MAX_ITEMS]]
            missing = [f"{d['door']['mark']}: {m}" for d in each for m in d.get("missing") or []]
            return {"status": "partial" if missing else "ok", "query": door, "group": True, "resolved_by": got["how"],
                    "count": len(got["doors"]), "doors": each, "conflicts": [c for d in each for c in d["conflicts"]],
                    "sources": [s for d in each for s in d["sources"]][:MAX_ITEMS], "looked_in": _DOOR_COVERAGE,
                    **({"missing": missing[:24]} if missing else {}), **_state(v)}
        else:
            return {**_not_in_record("Door", str(door), _DOOR_COVERAGE,
                                     got["candidates"] or [x["label"] for x in api.search(
                                         project_id, key, kinds=["opening"], limit=8, project_dir=project_dir)["results"]]),
                    "looked_in": _DOOR_COVERAGE, **_state(v)}
    eid = e["id"]
    rows = [_row_view(v, lk["to"]) for lk in v.outs(eid, "defined_by", "row")]
    fields = defaultdict(dict)
    for r in rows[:1]:
        for col, val in r["cells"].items():
            for name, rule in _DOOR_COLS.items():
                if rule.search(col):
                    fields[name][col] = val
    sets = []
    for lk in v.outs(eid, "hardware", "hardware_set"):
        hw = v.E[lk["to"]]
        hw_rows = [_row_view(v, d["to"]) for d in v.outs(hw["id"], "defined_by", "row")]
        hw_specs = [_spec_view(v, s["to"]) for s in v.outs(hw["id"], "hardware", "spec") + v.outs(hw["id"], "specified_in", "spec")]
        clause = next((s.get("source", {}).get("text") for s in v.outs(hw["id"], "hardware", "spec")), None)
        sets.append({"set": hw["label"], "from": v.src(lk.get("source")), "hardware_schedule": hw_rows,
                     # each item with its quantity, model, finish and maker (the row's, else the hardware section's)
                     "items": [{k: x[k] for k in x if k != "row"} for x in hw["facts"].get("items") or []],
                     **({"section_products": hw["facts"]["section_products"]} if hw["facts"].get("section_products") else {}),
                     "specification": hw_specs, "spec_text": (clause or "")[:400], "unresolved": v.unresolved(hw["id"])})
    rooms = [{"room": v.label(lk["to"]), "how": _method_word(lk), "source": v.src(lk.get("source"))}
             for lk in v.outs(eid, "located_in", "room")]
    if not rooms and rows:
        # FROM / TO columns that print a room NAME ("JANITOR"): the room, when exactly one room has that name
        by_name = defaultdict(list)
        for r in (x for x in v.E.values() if x["kind"] == "room"):
            if r["facts"].get("name"):
                by_name[printed(r["facts"]["name"])].append(r)
        for col, val in rows[0]["cells"].items():
            if re.search(r"\bFROM\b|\bTO\b", col, re.I) and len(by_name.get(printed(val), [])) == 1:
                rooms.append({"room": by_name[printed(val)][0]["label"], "side": col,
                              "how": "the door schedule names the room in its FROM/TO column", "source": rows[0]["source"]})
    same_room = v.E.get(f"room:{key}")
    door_specs = [_spec_view(v, lk["to"]) for lk in v.outs(eid, "specified_in", "spec")]
    out = {"status": "ok", "query": door, "door": {"id": eid, "mark": e["label"], "type": e["facts"].get("type"),
                                                   **({"opening_kind": e["facts"]["opening_kind"],
                                                       "opening_kind_from": e["facts"].get("opening_kind_from")}
                                                      if e["facts"].get("opening_kind") else {})},
           "specification": door_specs,
           "schedule_row": rows[0] if rows else None, "other_rows": rows[1:4], "fields": dict(fields),
           "hardware_sets": sets, "rooms": rooms, "sheets": v.sheets(eid), "conflicts": v.conflicts(eid),
           "unresolved": v.unresolved(eid),
           "sources": [s for s in [*(r["source"] for r in rows), *(x["from"] for x in sets)] if s][:MAX_ITEMS], **_state(v)}
    if same_room is not None and not rooms:
        out["room_with_this_number"] = same_room["label"]
    missing = []
    if not rows:
        missing.append("no schedule row defines this door")
    if not sets:
        missing.append("no hardware set is named for this door")
    for s in sets:
        if not s["specification"] and not s["hardware_schedule"]:
            missing.append(f"{s['set']}: no hardware schedule or specification section defines its contents")
    out["looked_in"] = _DOOR_COVERAGE
    if missing:
        out["status"], out["missing"] = "partial", missing
        pages = [page(v, r["source"]["sheet_id"], [r["source"].get("bbox_norm")], f"door {e['label']}'s schedule row",
                      pad=0.02, min_w=0.6, min_h=0.06) for r in rows[:1] if r.get("source") and r["source"].get("sheet_id")]
        pages += [page(v, s["sheet_id"], [s.get("bbox_norm")], f"door {e['label']}'s tag on the plan")
                  for s in (e.get("sources") or []) if s.get("via") == "drawn_tag" and s.get("sheet_id")][:1]
        _with_relevant(out, pages)
    return out


# ── schedule_facts ──────────────────────────────────────────────────────────

# what a person calls a schedule → the record's schedule kinds (classify.py), most specific first
SCHEDULE_WORDS = (
    (re.compile(r"\bhardware\b|\bhdwr?\b|\bhw\s*sets?\b", re.I), ("hardware", "door")),
    (re.compile(r"\broom\s+finish|\bfinish\s+schedule|\bfinishes\s+schedule|\broom\s+schedule", re.I), ("room_finish",)),
    (re.compile(r"\bdoors?\b|\bopenings?\b|\bframes?\b", re.I), ("door",)),
    (re.compile(r"\bwindows?\b|\bstorefronts?\b|\bglazing\s+types?\b", re.I), ("window",)),
    (re.compile(r"\bplumbing\b|\bwater\s+closets?|\blavator|\burinals?|\bsinks?\b|\bfaucets?", re.I), ("plumbing_fixture",)),
    (re.compile(r"\blight(?:ing)?\s+fixtures?|\bluminaires?|\blighting\b|\blights?\b|\bfixture\s+types?", re.I), ("lighting_fixture",)),
    (re.compile(r"\bpanel(?:board)?s?\b|\bbreakers?\b|\bcircuits?\b", re.I), ("panel",)),
    (re.compile(r"\bdiffusers?|\bgrilles?|\bregisters?|\bair\s+(?:devices?|distribution|inlets?|outlets?)", re.I), ("air_distribution",)),
    (re.compile(r"\bmechanical\s+equipment|\bequipment\b|\brtus?\b|\bahus?\b|\bheat\s+pumps?|\bfans?\b|\bunits?\b", re.I),
     ("mechanical_equipment", "equipment", "electrical_equipment")),
    (re.compile(r"\baccessor(?:y|ies)\b", re.I), ("toilet_accessory", "equipment")),
    (re.compile(r"\bsprinkler\s+heads?\b", re.I), ("fire_sprinkler",)),
    (re.compile(r"\bfeeders?\b|\bconductors?\b|\bwire\s+sizes?\b", re.I), ("conductor",)),
    (re.compile(r"\bmaterials?\b|\bfinish\s+(?:legend|materials?|codes?)\b|\bfinishes\b|\bcarpets?\b|\btile\b|\bpaints?\b", re.I),
     ("material", "room_finish")),
    (re.compile(r"\bsheet\s+(?:index|list)\b|\bdrawing\s+(?:index|list)\b", re.I), ("sheet_index",)),
    (re.compile(r"\brevisions?\b", re.I), ("revisions",)),
    (re.compile(r"\bfixtures?\b", re.I), ("plumbing_fixture", "lighting_fixture")),
)
_TYPE_COL = re.compile(r"^(?:(?:DOOR|PANEL|FRAME|FIXTURE|UNIT)\s+)?TYPES?\b|\bPANEL TYPE|\bDOOR TYPE\b|\bFRAME TYPE\b", re.I)
_HW_COL = re.compile(r"\bHARDWARE\b|\bHDWR?\b|\bHW\b(?:\s*SET)?", re.I)
_QTY_COL = re.compile(r"^(?:QTY|QUANTITY|COUNT|NO\.?|NUMBER)\b|\bQTY\b|\bQUANTITY\b", re.I)
_NAME_IN = re.compile(r"\bpanel(?:board)?(?:\s*[:#]\s*|\s+)(?!schedules?\b|board\b)([A-Z0-9][A-Z0-9().\-/]{0,12}?)(?=[\s?.,!;]|$)", re.I)
_SCHED_COVERAGE = ["every schedule the plan index read (title, kind, sheet, all rows and cells)",
                   "hardware sets and the door schedule's hardware column", "conflicts and near keys on the rows' codes"]
MAX_ROWS = 80


def _num(text) -> float | None:
    m = re.search(r"-?\d+(?:\.\d+)?", str(text or "").replace(",", ""))
    return float(m.group(0)) if m else None


def _item_lookup(v: _View, query: str):
    """(item type, schedules, how, rows) for an item type the question names (lintels, louvers, toilet partitions,
    overhead doors, footings, ...): resolve.schedules_for_item over every schedule; None when it names none."""
    names = resolve.item_types(query)
    if not names:
        return None
    scheds = [s for s in _kind(v, "schedule") if s["facts"].get("kind") not in ("title_block", "non_schedule", "sheet_index",
                                                                                 "revisions", "keynotes")]

    def rows_of(s):
        return [(rid, (v.E.get(rid) or {}).get("facts", {}).get("cells") or {}) for rid in s["facts"].get("row_ids") or []]
    for name in names:
        found, how, rows = resolve.schedules_for_item(scheds, name, rows_of)
        if found:
            return name, found, how, rows
    return names[0], [], "none", {}


def _singular(word: str) -> str:
    w = word.upper()
    if w.endswith("IES") and len(w) > 4:
        return w[:-3] + "Y"
    if w.endswith(("SES", "XES", "CHES", "SHES")) and len(w) > 4:
        return w[:-2]
    return w[:-1] if w.endswith("S") and not w.endswith("SS") and len(w) > 3 else w


def item_phrase(query: str, name: str) -> list[str]:
    """The words the question names the item by ("hand dryer", "water heater", "fire extinguisher"): the span of the
    item type's ask in the question, singular."""
    t = resolve.item_type(name)
    if t is None:
        return []
    m = t[1].search(" ".join(str(query or "").split()))
    if not m:
        return []
    return [_singular(w) for w in re.findall(r"[A-Za-z]{2,}", m.group(0))]


def item_rows(v: _View, words: list[str], limit: int = 16) -> list[dict]:
    """Every schedule row, of any schedule and discipline, whose cells print all the item's words (an electrical
    equipment schedule's "HAND DRYER" row beside the accessory schedule's), each with its schedule, sheet and the mark
    that owns it."""
    if not words:
        return []
    rxs = [re.compile(r"(?<![A-Z])" + re.escape(w) + r"(?:S|ES)?(?![A-Z])") for w in words]
    out = []
    for e in _kind(v, "row"):
        f = e["facts"]
        kind = ((v.E.get(f.get("schedule") or "") or {}).get("facts") or {}).get("kind")
        if kind in ("title_block", "non_schedule", "revisions", "sheet_index") or f.get("excluded"):
            continue
        text = " ".join(str(x) for x in (f.get("cells") or {}).values()).upper()
        if all(rx.search(text) for rx in rxs):
            owner = next((lk["from"] for lk in v.ins(e["id"], "defined_by") if lk["method"] != "near_key"), None)
            out.append(_row_brief(v, e["id"], schedule_kind=kind, mark=v.label(owner) if owner else ""))
            if len(out) >= limit:
                break
    return out


def items_across_schedules(v: _View, query: str, name: str, shown_rows=()) -> dict:
    """For an item type a question names: every row of every schedule that prints the item (rows the shown schedules
    already list are not repeated), and for each mark among them its rows on every schedule (mark_union: which row
    supplies the maker, the model, the electrical data)."""
    words = item_phrase(query, name)
    rows = item_rows(v, words)
    if not rows:
        return {}
    shown = set(shown_rows)
    items, done = [], set()
    for r in rows:
        owner = next((lk["from"] for lk in v.ins(r["id"], "defined_by") if lk["method"] != "near_key"), None)
        if owner and owner not in done and v.E.get(owner, {}).get("kind") == "code":
            done.add(owner)
            done.update(v.E[owner]["facts"].get("same_mark_in") or [])
            union = mark_union(v, v.E[owner])
            items.append({"mark": v.label(owner), "family": v.E[owner]["facts"].get("family"), **union})
    return {"item_words": " ".join(words).lower(), "rows": [r for r in rows if r["id"] not in shown],
            "items": items[:8]}


# ── an item asked in a room: "what sink goes in the break room" ───────────────

_LOCATION_COL = re.compile(r"\bLOCATION\b|^\s*(?:ROOM|RM\.?|SPACE)(?:\s*(?:NO\.?|NUMBER|NAME|#))?\s*$|\bAREA\s+SERVED\b|"
                           r"\bSERVES\b|\bSERVING\b|\bROOMS?\b", re.I)
_ITEM_STOP = {"THE", "A", "AN", "OF", "KIND", "TYPE", "MAKE", "MODEL", "WHAT", "WHICH", "IS", "ARE", "GOES", "GO", "IN",
              "AT", "FOR", "INSTALLED", "USED", "LOCATED", "SHOWN", "SCHEDULED", "PROVIDED", "THERE", "THIS", "THAT",
              "ROOM", "SPECIFIED", "REQUIRED", "WILL", "BE", "GETS", "GET", "SHOULD", "NEW"}


def _room_words(e: dict) -> list[str]:
    name = str(e["facts"].get("name") or "")
    return [w for w in re.findall(r"[A-Z]{3,}", name.upper()) if w not in ("ROOM", "AREA", "SPACE")]


def _cell_names_room(val, e: dict) -> bool:
    """A location cell that places the row in this room: its number, or its name's words (BREAK ROOM / BREAKROOM)."""
    text = str(val or "").upper()
    num = canonical(e["facts"].get("number") or e["key"].split("@")[0])
    if num and num in {canonical(t) for t in re.split(r"[\s,/;&()]+", text)}:
        return True
    words = _room_words(e)
    flat = re.sub(r"[^A-Z]", "", text)
    return bool(words) and (all(re.search(r"\b" + w, text) for w in words) or "".join(words) in flat)


_NOT_ITEM_KINDS = ("title_block", "non_schedule", "revisions", "sheet_index", "panel", "conductor", "keynotes",
                   "room_schedule")      # a room list names rooms, never an item


def item_words(item: str) -> list[str]:
    """The words an item is asked by ("the sink", "light fixtures", "water heater" → SINK / LIGHT FIXTURE / WATER HEATER),
    singular, without question words."""
    return [_singular(w) for w in re.findall(r"[A-Za-z]{2,}", str(item or "")) if w.upper() not in _ITEM_STOP][:4]


def item_facts(project_id: str, query: str, *, item: str = "", room: str = "", project_dir: Path | None = None) -> dict:
    """An item asked in a room ("what sink goes in the break room", "what light fixture is in office 204"): the item's
    schedule rows whose location / room column or plan tags place it in that room first, then every row of the item on
    every schedule (each mark's rows across schedules: maker, model, trim, electrical), and the room's own identity and
    tied notes only as context. Never the room's finishes in place of the item."""
    v = _View(_record(project_id, project_dir))
    got = resolve.resolve_rooms(_kind(v, "room"), re.sub(r"^\s*(?:ROOM|RM\.?)\s*", "", str(room or ""), flags=re.I))
    rooms = got["rooms"][:6]
    from .marks import mark_core
    marks = [h for h in _marks(v, item) if h["kind"] == "code"] if re.search(r"\d", item or "") else []
    words = [] if marks else item_words(item)
    rows = []
    if marks:
        for e in marks[:3]:
            rows += [_row_brief(v, r, mark=e["label"]) for r in _defining_rows(v, e["id"])]
    elif words:
        rows = item_rows(v, words, limit=40)
        # a schedule titled by the item ("light fixture" → LIGHTING FIXTURE SCHEDULE): all its rows, whatever they print
        stems = [w[:5] for w in words]
        have = {r["id"] for r in rows}
        for sch in _kind(v, "schedule"):
            title = str(sch["facts"].get("title") or "").upper()
            if sch["facts"].get("kind") in _NOT_ITEM_KINDS or not all(re.search(r"\b" + re.escape(st), title) for st in stems):
                continue
            rows += [_row_brief(v, rid, schedule_kind=sch["facts"].get("kind"), mark=v.label(o) if (o := next(
                (lk["from"] for lk in v.ins(rid, "defined_by") if lk["method"] != "near_key"), None)) else "")
                for rid in sch["facts"].get("row_ids") or [] if rid in v.E and rid not in have][:40]
        if not rows and len(words) > 1:
            rows = item_rows(v, words[-1:], limit=40)       # "the kitchen sink": the rows of sinks
        # rows that ARE items first (a fixture, equipment, accessory row); keynote and reference rows that only name it last
        rows.sort(key=lambda r: r.get("schedule_kind") in _NOT_ITEM_KINDS or r.get("schedule_kind") in ("keynotes", "reference_table"))
    owners = {}
    for r in rows:
        owner = next((lk["from"] for lk in v.ins(r["id"], "defined_by") if lk["method"] != "near_key"), None)
        if owner:
            owners.setdefault(owner, []).append(r["id"])
    in_room, how = [], {}
    room_ids = {e["id"] for e in rooms}
    for r in rows:
        f = (v.E.get(r["id"]) or {}).get("facts") or {}
        for col, val in (f.get("cells") or {}).items():
            if _LOCATION_COL.search(col) and any(_cell_names_room(val, e) for e in rooms):
                how[r["id"]] = f"its {col} column prints \"{str(val)[:80]}\""
                break
        owner = next((o for o, rids in owners.items() if r["id"] in rids), None)
        if r["id"] not in how and owner:
            for lk in v.outs(owner, "located_in", "room"):
                if lk["to"] in room_ids:
                    how[r["id"]] = f"its mark is tied to the room on the plans ({_method_word(lk)})"
                    break
        if r["id"] in how:
            in_room.append({**r, "how": how[r["id"]]})
    # codes tied to the room on the plans whose rows print the item's words, though no row named the room
    for e in rooms:
        for lk in v.ins(e["id"], "located_in", "code"):
            for rid in _defining_rows(v, lk["from"]):
                text = " ".join(str(x) for x in ((v.E[rid]["facts"].get("cells")) or {}).values()).upper()
                if rid not in how and (marks or (words and all(re.search(r"(?<![A-Z])" + re.escape(w), text) for w in words))):
                    how[rid] = f"its mark {v.label(lk['from'])} is tied to the room on the plans ({_method_word(lk)})"
                    in_room.append({**_row_brief(v, rid, mark=v.label(lk["from"])), "how": how[rid]})
    items = []
    for owner in list(owners)[:6]:
        if v.E.get(owner, {}).get("kind") == "code":
            items.append({"mark": v.label(owner), "family": v.E[owner]["facts"].get("family"), **mark_union(v, v.E[owner])})
    ctx = [{"id": e["id"], "number": e["facts"].get("number"), "name": e["facts"].get("name"), "level": e["facts"].get("level"),
            "sheets": v.sheets(e["id"])[:8]} for e in rooms]
    what = " ".join(words).lower() or ", ".join(m["label"] for m in marks) or str(item)
    where = ", ".join(f"{c['number']} {c['name'] or ''}".strip() for c in ctx) or str(room)
    if in_room:
        say = f"{len(in_room)} row(s) place the {what} in {where}; every {what} the schedules print is listed after them."
    elif rows:
        say = (f"No schedule row or plan tag places a {what} in {where} (location columns and the room's plan tags were "
               f"checked); every {what} the schedules print is listed ({len(rows)} row(s)), so the one for this room is "
               "not settled by the record.")
    else:
        say = f"No schedule row in the record prints \"{what}\"."
    status = "ok" if in_room else "partial" if rows else "not_in_record"
    out = {"status": status, "query": query, "item": what, "item_words": words, "marks": [m["label"] for m in marks],
           "room": ctx[0] if len(ctx) == 1 else None, "rooms": ctx, "room_resolved_by": got.get("how"),
           "in_room": in_room[:12], "rows": [r for r in rows if r["id"] not in how][:24], "items": items[:6], "say": say,
           "notes_tied": [n for e in rooms for n in room_notes(v, e["id"])
                          if not words or any(w.lower() in n["text"].lower() for w in words)][:6],
           "sources": [r["source"] for r in in_room + rows if r.get("source")][:MAX_ITEMS],
           "looked_in": ["schedule rows of every schedule printing the item (location / room / area served columns)",
                         "plan tags of the item's marks tied to the room", "the room's tied notes"], **_state(v)}
    labels = [{**x, "room": e["facts"].get("number")} for e in rooms[:3] for x in printed_in_room(v, e, words or
                                                                                               [m["label"] for m in marks])]
    if labels:
        # what the room's plans print in it (equipment, casework, specialties): the labels naming the item first; the
        # rest as context for an item the question names in other words ("athletic equipment": BATTING CAGES)
        out["printed_in_room"] = labels[:MAX_PRINTED_IN_ROOM]
        out["printed_in_room_note"] = PRINTED_IN_ROOM_NOTE
        named = [x for x in labels if x.get("names_item")]
        out["looked_in"].append("labels printed in the room on its plans")
        if named and not in_room:
            out["say"] = say = (say + f" {len(named)} label(s) printed in {where} on its plans name it: "
                                + "; ".join(f"\"{x['text']}\" ({x['sheet']}, {x['method']})" for x in named[:4]) + ".")
            if status == "not_in_record":
                status = out["status"] = "partial"
    if not rooms:
        out["missing"] = [f"no room in the record matches \"{room}\"; every {what} the schedules print is listed"]
        out["status"] = "partial" if rows else "not_in_record"
    elif not in_room:
        out["missing"] = [say]
    if status == "not_in_record":
        out.update({k: val for k, val in _not_in_record("Item", what, out["looked_in"]).items() if k not in ("status", "query")})
        out["say"] = say
    return out


_ON_SHEET = re.compile(r"\b(?:on|in|from|of|at|sheet|drawing|page|dwg)\.?\s+(?:the\s+)?(?:sheet|drawing|page|dwg)?\.?\s*"
                       r"([A-Z]{1,4}[-. ]?\d{1,4}(?:[.\-]\d{1,3}){0,2}[A-Z]{0,2})(?![\w-])|"
                       r"^\s*(?:what(?:'s|\s+is)|whats)\s+(?:on\s+)?([A-Z]{1,4}[-. ]?\d{1,4}(?:[.\-]\d{1,3}){0,2}[A-Z]{0,2})\s*\??\s*$", re.I)
_SHEET_ONLY_KINDS = ("title_block", "non_schedule", "revisions")


def named_sheets_in(v: _View, query: str) -> list[str]:
    """Sheet keys a question names as the place to look ("schedules on A251A", "what's on sheet M-801"): a sheet
    number of the set printed after on / in / from / sheet. A bare number elsewhere in the question (a room A101) is
    not a sheet named."""
    from .inventory import sheet_key
    by = {}
    for e in _kind(v, "sheet"):
        if e["facts"].get("superseded_by"):
            continue
        n = e["facts"].get("number") or (e["facts"].get("number_from_index") or {}).get("number")
        if n:
            by.setdefault(sheet_key(n), []).append(e["key"])
    out = []
    for m in _ON_SHEET.finditer(str(query or "")):
        tok = m.group(1) or m.group(2)
        for key in by.get(sheet_key(tok.upper()), []):
            if key not in out:
                out.append(key)
    return out


def _schedules_for(v: _View, query: str, kinds=(), sheets: bool = False) -> tuple[list[dict], str]:
    """(schedules, how): a sheet the question names first (that sheet's own schedules, of the kind asked when it holds
    one, never another sheet's: "sheet_none:<number>" when it holds none); then by a name printed in the title
    ("panel B", "Panel: E(E)"), else by the item type asked (resolve.ITEM_TYPES: title, headers, kind), else by kind
    words, else by title words."""
    q = " ".join(str(query or "").split())
    wants_index = ("sheet_index" in (kinds or ())) or bool(re.search(r"\b(?:sheet|drawing)\s+(?:index|list)\b", q, re.I))
    drop_kinds = ("title_block", "non_schedule") if wants_index else ("title_block", "non_schedule", "sheet_index")
    scheds = [s for s in _kind(v, "schedule") if s["facts"].get("kind") not in drop_kinds]
    on = named_sheets_in(v, q) if sheets else []
    if on:
        mine = [s for s in scheds if s["facts"].get("sheet") in on and s["facts"].get("kind") not in _SHEET_ONLY_KINDS]
        rest = re.sub(_ON_SHEET, " ", q)
        if mine and (kinds or re.search(r"[a-z]{3,}", rest, re.I)):
            got, how = _schedules_for_in(v, rest, kinds, mine)
            if got:
                return got, f"sheet:{how}"
        if mine:
            # every schedule printed on the sheet, the read tables (reference tables) after the titled schedules
            mine.sort(key=lambda s: (s["facts"].get("kind") == "reference_table", str(s["facts"].get("title") or "")))
            return mine, "sheet"
        return [], "sheet_none:" + ", ".join(v.number.get(k, k) for k in on)
    return _schedules_for_in(v, q, kinds, scheds)


_TITLE_FILLER = {"SCHEDULE", "SCHEDULES", "THE", "AND", "FOR", "WITH", "TABLE", "NEW", "EXISTING"}


def _titled_in_ask(q: str, scheds) -> list[dict]:
    """Schedules whose printed title the question names in full (two or more distinctive words, a plural allowed):
    "the fixture basis of design" is the FIXTURE BASIS OF DESIGN table, never the PLUMBING FIXTURE COUNT its kind words
    would pick (demo set A401, platform verification 2026-11-30). Longest title first."""
    asked = set(re.findall(r"[A-Z0-9]+", str(q or "").upper()))
    asked |= {w[:-1] for w in asked if w.endswith("S") and len(w) > 3}
    out = []
    for s in scheds:
        words = [w for w in re.findall(r"[A-Z0-9]+", str(s["facts"].get("title") or "").upper())
                 if w not in _TITLE_FILLER and (len(w) >= 3 or w.isdigit())]
        if len(set(words)) >= 2 and all(w in asked for w in words):
            out.append((len(set(words)), s))
    return [s for _, s in sorted(out, key=lambda x: -x[0])]


def _schedules_for_in(v: _View, q: str, kinds, scheds) -> tuple[list[dict], str]:
    found, how = _schedules_for_in_base(v, q, kinds, scheds)
    if kinds or how.startswith(("name", "item_not_found")):
        return found, how
    titled = _titled_in_ask(q, scheds)
    if not titled or (found and found[0] in titled):
        return found, how
    # the schedule the ask names by its printed title leads; what the kind or item words found follows it
    return titled + [s for s in found if s not in titled], (how or "title")


def _schedules_for_in_base(v: _View, q: str, kinds, scheds) -> tuple[list[dict], str]:
    ids = {s["id"] for s in scheds}
    kinds = tuple(kinds or ())
    if not kinds and not _NAME_IN.search(q):
        item = _item_lookup(v, q)
        if item is not None:
            name, found, how, _ = item
            found = [s for s in found if s["id"] in ids]
            if found or len(ids) == len([s for s in _kind(v, "schedule") if s["facts"].get("kind") not in ("title_block", "non_schedule")]):
                return found, (f"item:{name}" if found else f"item_not_found:{name}")
    if not kinds:
        for rule, ks in SCHEDULE_WORDS:
            if rule.search(q):
                kinds = ks
                break
    named = []
    for m in _NAME_IN.finditer(q):
        name = canonical(m.group(1))
        if not name or name in ("THE", "THIS", "THAT", "SCHEDULE", "PLAN", "SHEET", "A"):
            continue
        for s in scheds:
            title = str(s["facts"].get("title") or "").upper()
            tail = canonical(re.split(r"[:#]", title)[-1]) if re.search(r"[:#]", title) else ""
            if tail == name or re.search(r"\bPANEL\s*[:#]?\s*" + re.escape(m.group(1).upper()) + r"(?![\w(])", title):
                named.append(s)
    if named:
        return named, "name"
    asked = [m.group(1) for m in _NAME_IN.finditer(q) if canonical(m.group(1))]
    if asked:
        kinds = kinds or ("panel",)
        hits = [s for s in scheds if s["facts"].get("kind") in kinds]
        return hits, "name_not_found:" + asked[0]
    words = [w for w in re.findall(r"[A-Z]{3,}", q.upper()) if w not in ("THE", "WHAT", "HOW", "MANY", "SCHEDULE",
                                                                        "SCHEDULES", "ARE", "THERE", "LIST", "WHICH")]

    def titled_first(found: list[dict]) -> list[dict]:
        # of several schedules of the kind, the one whose printed title carries the ask's words leads ("fan schedule":
        # FAN SCHEDULE before the AIR HANDLING UNIT SCHEDULE; platform e2e 2026-11-24, it came fifth of six)
        return sorted(found, key=lambda s: -sum(w in str(s["facts"].get("title") or "").upper() for w in words))
    if kinds:
        hits = [s for s in scheds if s["facts"].get("kind") in kinds]
        if kinds in (("plumbing_fixture", "lighting_fixture"), ("hardware", "door")) and hits:
            return titled_first(hits), "kind"   # both: "the fixtures"; hardware sets live in the door schedule's column too
        for k in kinds:                # else the most specific kind the set has
            first = [s for s in hits if s["facts"].get("kind") == k]
            if first:
                return titled_first(first), "kind"
    if words:
        def _word_hits(title_str: str) -> int:
            t_up = str(title_str or "").upper()
            return sum(1 for w in words if re.search(rf"\b{re.escape(w)}\b", t_up))
        scored = sorted(((_word_hits(s["facts"].get("title")), s) for s in scheds), key=lambda x: -x[0])
        best = [s for n, s in scored if n and n == scored[0][0]]
        # one shared word of several is no match ("metal wall panels" is not BARS CENTERED IN WALL)
        if best and scored[0][0] >= min(2, len(set(words))):
            return best, "title"
    return [], ""


def _sheet_label(v: _View, key: str) -> str:
    from .specs import sheet_label
    return sheet_label(key, {k: n for k, n in v.number.items() if n != k})


_MODEL_TOKEN = re.compile(r"(?<![\w-])([A-Z0-9]{1,8}(?:[-/.][A-Z0-9]{1,8}){0,3})(?![\w-])", re.I)


def rows_naming_tokens(v: _View, query: str, scheds) -> list[dict]:
    """Rows of these schedules whose cells print a model / catalog number the question names (a token of four or more
    characters with letters and digits, as printed): "K-2214", "Z6953-XL"."""
    toks = {t.upper() for t in _MODEL_TOKEN.findall(str(query or "")) if len(t) >= 4 and re.search(r"\d", t)
            and re.search(r"[A-Z]", t, re.I)}
    if not toks:
        return []
    out = []
    for s in scheds:
        for rid in s["facts"].get("row_ids") or []:
            cells = ((v.E.get(rid) or {}).get("facts") or {}).get("cells") or {}
            text = " ".join(str(x) for x in cells.values()).upper()
            hit = [t for t in toks if re.search(r"(?<![\w-])" + re.escape(t) + r"(?![\w-])", text)]
            if hit:
                out.append({**_row_brief(v, rid), "printed": hit})
    return out[:6]


def drawing_products_of(v: _View, name: str, limit: int = 6) -> list[dict]:
    """The products the drawings print (basis-of-design callouts, legend products) whose item type is `name`, typed by
    their own words and the schedule or legend they sit in, never by a neighbouring heading (derive.product_item_type);
    the printed heading is kept as printed."""
    from .marks import product_item_type
    listed = ((((v.r.get("parts") or {}).get("plans") or {}).get("sheet_specs") or {}).get("drawing_products")) or []
    if not listed:
        return []
    holders = _kind(v, "schedule") + _kind(v, "legend")
    out = []
    for p in listed:
        it = p.get("item_type") or product_item_type(holders, p)
        if it == name:
            out.append({"text": p["text"], "item_type": it, "printed_under": p.get("heading") or "",
                        "basis_of_design": bool(p.get("basis_of_design")), "code": p.get("code") or "",
                        "sheet": v.number.get(p.get("sheet") or "", p.get("sheet")),
                        "source": v.src({"sheet_id": p.get("sheet"), "bbox_norm": p.get("bbox"), "text": p["text"]})})
            if len(out) >= limit:
                break
    return out


def _item_context(v: _View, name: str, mentions_too: bool = True) -> dict:
    """What else the record holds on an item type: openings of that kind (overhead doors marked by their rows), the
    specification sections for it (by title, or linked from those openings), and notes, legend entries and scope keys
    that mention it (a plan note "NEW INSULATED OVERHEAD DOOR")."""
    t = resolve.item_type(name)
    if t is None:
        return {}
    _, ask, title_rx, _, _, row_rx = t
    kind = {"overhead door": "overhead"}.get(name)
    openings = [e for e in _kind(v, "opening") + _kind(v, "code") if kind and e["facts"].get("opening_kind") == kind]
    spec_ids = []
    for e in openings:
        spec_ids += [lk["to"] for lk in v.outs(e["id"], "specified_in", "spec") if lk["to"] not in spec_ids]
    spec_rx = resolve.ITEM_SPEC_TITLE.get(name, title_rx)
    spec_ids += [s["id"] for s in _kind(v, "spec") if spec_rx.search(str(s["facts"].get("title") or "")) and s["id"] not in spec_ids]
    # sections whose own clauses name the item ("Exterior wall units, including wall caps, lintels, and sills")
    clause_hits = []
    for c in (((v.r.get("parts") or {}).get("plans") or {}).get("sheet_specs") or {}).get("clauses") or []:
        if ask.search(str(c.get("text") or "")) and len(clause_hits) < 6:
            clause_hits.append({"section": c.get("section"), "text": str(c["text"])[:240],
                                "sheet": _sheet_label(v, c.get("sheet") or ""), "sheet_id": c.get("sheet"),
                                "bbox": c.get("bbox")})
    mentions = []
    for e in (_kind(v, "note") + _kind(v, "legend") + _kind(v, "scope_key")) if mentions_too else []:
        text = str(e["facts"].get("text") or e["facts"].get("description") or "")
        if ask.search(text):
            src = (e.get("sources") or [None])[0]
            mentions.append({"kind": e["kind"], "text": text[:240], "sheet": v.number.get((src or {}).get("sheet_id") or "", ""),
                             "source": v.src(src)})
    out = {}
    products = drawing_products_of(v, name)
    if products:
        out["drawing_products"] = products
    if openings:
        out["openings"] = [{"mark": e["label"], "kind": e["kind"], "said": e["facts"].get("opening_kind_from"),
                            "sheets": v.sheets(e["id"])[:6]} for e in openings[:30]]
    if spec_ids:
        out["specification"] = [_spec_view(v, sid) for sid in spec_ids[:3]]
    if mentions:
        out["mentions"] = mentions[:12]
    if clause_hits:
        out["spec_clauses"] = clause_hits
    return out


def _schedule_view(v: _View, s: dict, want: str = "", only_rows=None) -> dict:
    f = s["facts"]
    rows = [_row_view(v, rid) for rid in f.get("row_ids") or [] if rid in v.E and (only_rows is None or rid in only_rows)]
    kept = [r for r in rows if not r.get("excluded")]
    headers = f.get("headers") or []
    out = {"schedule": f.get("title") or s["label"], "kind": f.get("kind"), "sheet": f.get("sheet_number") or v.number.get(f.get("sheet") or "", ""),
           "sheet_id": f.get("sheet"), "headers": headers, "row_count": len(kept), "keys": [r["row"] for r in kept],
           "rows": [{"n": i + 1, "row": r["row"], "cells": r["cells"], "source": r["source"],
                     **{k: r[k] for k in ("notes_keyed", "uncertain_cells", "abbreviations") if r.get(k)}}
                    for i, r in enumerate(kept[:MAX_ROWS])],
           **({"notes": f["notes"]} if f.get("notes") else {}),
           "source": v.src((s.get("sources") or [None])[0])}
    out["all_rows_listed"] = len(kept) <= MAX_ROWS
    same = {k: n for k, n in Counter(canonical(r["row"]) for r in kept).items() if n > 1 and (k or f.get("read_by") != "text")}
    if same:
        # two rows printed with one key (two sprinkler heads both 1/2" ORF, their SYMBOL a graphic): distinct rows,
        # numbered, never one row
        out["same_key_rows"] = {next(r["row"] for r in kept if canonical(r["row"]) == k) or "(blank)": n for k, n in same.items()}
    grid = f.get("grid_rows")
    heads = {canonical(h) for h in headers}
    from .plans import label_row
    # a header line read as a row, or a TOTAL / summary label line, is not a row of the schedule
    data_rows = [r for r in rows if not (canonical(r["row"]) and canonical(r["row"]) in heads)
                 and not label_row(r["row"], (v.E.get(r.get("id") or "") or {}).get("facts", {}).get("cells") or r["cells"])]
    if isinstance(grid, int) and grid != len(data_rows) and not f.get("read_by") and f.get("kind") not in (
            "panel", "conductor", "revisions", "sheet_index", "title_block", "non_schedule"):    # a panel's header block is no row
        out["row_count_check"] = {"record_rows": len(data_rows), "grid_rows": grid,
                                  "say": f"the table reader gave {len(data_rows)} row(s) for {out['schedule']}, but the sheet's "
                                         f"ruled grid prints {grid} data row(s): check the rows against the sheet"}
    if f.get("read_by") == "grid":
        out["read_by"] = "the sheet's ruled grid (the table reader did not read this schedule on its own)"
    elif f.get("read_by") == "text":
        out["read_by"] = ("the sheet's aligned text (a civil / site table no ruled grid was read for)"
                          + ("" if f.get("title_read", True) else "; its printed title was not read, so it is named by its headers"))
        empty = [h for h in headers if not any(str(r["cells"].get(h) or "").strip() for r in kept)]
        if empty:
            # a column printed on the sheet whose values the text layer did not carry (symbols, rotated or vector text)
            out["columns_not_read"] = empty
            out["read_by"] += f"; no value was read under {', '.join(empty)}: read those on the sheet"
    codes = [lk["from"] for rid in f.get("row_ids") or [] for lk in v.ins(rid, "defined_by", "code") if lk["method"] != "near_key"]
    mism = mark_mismatches(v, codes)
    if mism:
        out["mark_mismatches"] = mism
    if len(kept) > MAX_ROWS:
        out["rows_truncated"] = len(kept) - MAX_ROWS
    if len(kept) != len(rows):
        out["excluded_rows"] = [r["row"] for r in rows if r.get("excluded")]
    for col in headers[1:]:
        if _TYPE_COL.search(col):
            counts = defaultdict(list)
            for r in kept:
                if r["cells"].get(col):
                    counts[r["cells"][col]].append(r["row"])
            if counts:
                out.setdefault("by_column", {})[col] = {k: {"count": len(vv), "rows": vv} for k, vv in counts.items()}
        if _HW_COL.search(col):
            sets = defaultdict(list)
            for r in kept:
                sets[r["cells"].get(col) or "(blank)"].append(r["row"])
            out["hardware_sets"] = {k: {"count": len(vv), "doors": vv} for k, vv in sorted(sets.items())}
        if _QTY_COL.search(col):
            vals = [_num(r["cells"].get(col)) for r in kept]
            if any(x is not None for x in vals):
                out.setdefault("totals", {})[col] = sum(x for x in vals if x is not None)
    if f.get("low_confidence"):
        out["low_confidence"] = True
    conflicts, twins = [], []
    for r in kept:
        for eid in (f"code:{canonical(r['row'])}", f"opening:{canonical(r['row'])}"):
            if eid in v.E:
                conflicts += [{**c, "about": r["row"]} for c in v.conflicts(eid)]
                twins += [{**t, "of": r["row"]} for t in near_keys(v, eid)]
    out["conflicts"], out["near_keys"] = conflicts[:12], twins[:12]
    boxes = [(s.get("sources") or [{}])[0].get("bbox_norm")] + [(r["source"] or {}).get("bbox_norm") for r in kept]
    out["region"] = page(v, f.get("sheet") or "", [b for b in boxes if b], f"the {out['schedule']} table", pad=0.03)
    return out


_LEGEND_STOP = {"WHAT", "WHICH", "TYPES", "TYPE", "THE", "ARE", "THERE", "FIRST", "SECOND", "THIRD", "FLOOR", "LEVEL",
                "SHOWN", "LIST", "HOW", "MANY", "KINDS", "PLAN", "PLANS", "SHEET"}


def _legends_for(v: _View, query: str, with_ids: bool = False):
    """Legend entries whose legend title carries the ask's words ("ceiling types" → CEILING LEGEND), current sheets
    (with their entity ids, ``with_ids``: (ids, entries))."""
    words = [w for w in re.findall(r"[A-Z]{3,}", str(query or "").upper()) if w not in _LEGEND_STOP]
    words += [{"RCP": "CEILING"}.get(w, "") for w in words if w == "RCP"]
    words = [w.rstrip("S") for w in words if w]
    if not words:
        return ([], []) if with_ids else []
    need = min(2, len(set(words)))      # one shared word of several ("WALL" of "metal wall panels") is no match
    hits = [lg for lg in _kind(v, "legend")
            if sum(w in str(lg["facts"].get("legend_title") or "").upper() for w in set(words)) >= need
            and (lg["facts"].get("code") or lg["facts"].get("description"))]
    entries = [_legend_view(v, lg["id"]) for lg in hits[:30]]
    return ([lg["id"] for lg in hits[:30]], entries) if with_ids else entries


def _legend_split_say(split: dict) -> str:
    if not split["asked"]:
        return ""
    gone = split["not_drawn"]
    return (f" Legend entries drawn in {', '.join(split['asked'])}: {len(split['kept'])}"
            + (f"; not drawn in it: {', '.join(str(g['code'] or g['legend']) for g in gone)}" if gone else "")
            + " (a legend shared by the sheet's views applies to a view only where its tag is drawn).")


def schedule_facts(project_id: str, query: str, *, want: str = "", kinds=(), project_dir: Path | None = None) -> dict:
    """A schedule's rows with all their cells, counts by type and by hardware set, quantity totals, conflicts and near
    keys, sources and the table's region; for "how many doors are on the door schedule", "list the light fixture
    types", "what hardware sets", "what's on panel B". Several schedules of the kind are each returned."""
    v = _View(_record(project_id, project_dir))
    found, how = _schedules_for(v, query, kinds, sheets=True)
    if how.startswith("sheet_none:"):
        # the sheet named holds no schedule: said plainly, with what the sheet does print; never another sheet's
        num = how.split(":", 1)[1]
        on = named_sheets_in(v, query)
        lids = [lg["id"] for lg in _kind(v, "legend") if set(lg.get("sheet_ids") or []) & set(on)][:20]
        legends = [_legend_view(v, lid) for lid in lids]
        split = legend_view_split(v, lids, legends, query)
        legends = split["kept"]
        say = f"No schedule printed on {num} is in the project record (every table the plan index read on {num} was checked)."
        say += _legend_split_say(split)
        out = {"status": "partial" if legends else "not_in_record", "query": query, "want": want or "rows",
               "matched_by": "sheet", "sheets_named": [v.number.get(k, k) for k in on], "schedules": [], "say": say,
               "legend_entries_on_sheet": legends, "conflicts": [], "near_keys": [],
               "missing": [say], "looked_in": _SCHED_COVERAGE, "searched": _SCHED_COVERAGE, "suggestions": [],
               "sources": [x["source"] for x in legends if x.get("source")][:MAX_ITEMS], **_state(v)}
        return _with_relevant(out, [page(v, k, [], f"sheet {v.number.get(k, k)}, named in the question") for k in on])
    item = how.split(":", 1)[1] if how.startswith(("item:", "item_not_found:")) else ""
    if how.startswith("item_not_found:"):
        # the question names an item type no schedule in the record is for: said plainly, never another schedule
        ctx = _item_context(v, item)
        t = resolve.item_type(item)
        views = details_about(v, t[2], query) if t else []
        if views:
            # the item is detailed, not scheduled (sign types, transition strips, accessories): those details
            ctx["details"] = views
        titles = sorted({f"{s['facts'].get('title')} ({s['facts'].get('sheet_number') or v.number.get(s['facts'].get('sheet') or '', '')})"
                         for s in _kind(v, "schedule") if s["facts"].get("title") and s["facts"].get("kind") not in (
                             "reference_table", "title_block", "non_schedule", "keynotes", "sheet_index", "revisions")})
        say = (f"No {item} schedule is in the project record (every schedule's title, headers and kind were checked, "
               f"{len(_kind(v, 'schedule'))} tables).")
        across = items_across_schedules(v, query, item)
        if across:
            # no schedule of its own, but rows of other schedules print the item: those rows, every schedule's
            ctx["across_schedules"] = across
            say += (f" {len(across['rows'])} row(s) of other schedules print \"{across['item_words']}\": "
                    + ", ".join(sorted({f"{r.get('schedule')} ({r.get('sheet')})" for r in across["rows"]})) + ".")
        if ctx:
            say += " What the record does hold on it is listed: " + ", ".join(
                {"openings": "openings scheduled as that kind", "specification": "specification sections",
                 "mentions": "plan notes and legend entries", "spec_clauses": "specification clauses naming it",
                 "details": "the details that show it, with their printed callouts",
                 "across_schedules": "the rows of other schedules that print it",
                 "drawing_products": "products the drawings print for it"}.get(k, k.replace("_", " "))
                for k in ctx) + "."
        out = {"status": "ok" if ctx.get("details") else "partial" if ctx else "not_in_record", "query": query,
               "want": want or "rows", "matched_by": "item_type", "item_type": item, "schedules": [], "say": say, **ctx,
               "schedules_in_record": titles[:30], "conflicts": [], "near_keys": [],
               "missing": [f"no {item} schedule in the record"], "looked_in": _SCHED_COVERAGE,
               "searched": _SCHED_COVERAGE, "suggestions": titles[:8],
               "sources": ([r["source"] for r in (ctx.get("across_schedules") or {}).get("rows") or [] if r.get("source")]
                           + [m["source"] for m in ctx.get("mentions") or [] if m.get("source")])[:MAX_ITEMS], **_state(v)}
        pages = [page(v, r["source"]["sheet_id"], [r["source"].get("bbox_norm")], f"{item}: {r.get('schedule')} row {r.get('row')}")
                 for r in ((ctx.get("across_schedules") or {}).get("rows") or [])[:2] if (r.get("source") or {}).get("sheet_id")]
        pages += [page(v, m["source"]["sheet_id"], [m["source"].get("bbox_norm")], f"{item}: {m['text'][:60]}", pad=0.06)
                  for m in (ctx.get("mentions") or [])[:2] if (m.get("source") or {}).get("sheet_id")]
        return _with_relevant(out, pages) if pages else out
    if not found:
        lids, legends = _legends_for(v, query, with_ids=True)
        split = legend_view_split(v, lids, legends, query)
        legends = split["kept"]
        if legends or split["not_drawn"]:
            # no schedule of that kind, but a legend lists the types ("CEILING LEGEND" on the RCP)
            pages = []
            for lg in legends:
                src = lg.get("source") or {}
                if src.get("sheet_id") and not any(p["sheet_id"] == src["sheet_id"] for p in pages):
                    pages.append(page(v, src["sheet_id"], [x["source"]["bbox_norm"] for x in legends
                                                           if (x.get("source") or {}).get("sheet_id") == src["sheet_id"]
                                                           and x["source"].get("bbox_norm")], f"the {lg['legend']} legend", pad=0.03))
            out = {"status": "partial", "query": query, "want": want or "rows", "matched_by": "legend", "schedules": [],
                   "legend_entries": legends, "conflicts": [], "near_keys": [],
                   **({"view_asked": split["asked"], "legend_entries_not_drawn_in_view": split["not_drawn"],
                       "say_view": _legend_split_say(split).strip()} if split["asked"] else {}),
                   "missing": ["no schedule of this kind; the legend entries that list it are given"],
                   "sources": [x["source"] for x in legends if x.get("source")][:MAX_ITEMS], "looked_in": _SCHED_COVERAGE,
                   **_state(v)}
            return _with_relevant(out, pages)
        titles = sorted({f"{s['facts'].get('title')} ({s['facts'].get('sheet_number')})" for s in _kind(v, "schedule")
                         if s["facts"].get("title") and s["facts"].get("kind") not in ("reference_table", "title_block",
                                                                                         "non_schedule", "keynotes")})
        return {**_not_in_record("Schedule", str(query), _SCHED_COVERAGE, titles[:12]), "looked_in": _SCHED_COVERAGE,
                "schedules_in_record": len(_kind(v, "schedule")), **_state(v)}
    if how.startswith("name_not_found:"):
        # "what's on panel DP-A" and no schedule is titled DP-A: what the record holds on that name, the panel
        # schedules it does hold, and their sheets to read (the panel may be printed without a readable title)
        name = how.split(":", 1)[1]
        mark = lookup_mark(project_id, name, project_dir=project_dir)
        pages = []
        for sch in found:
            sid = sch["facts"].get("sheet") or ""
            if sid and not any(p["sheet_id"] == sid for p in pages):
                pages.append(page(v, sid, [], f"the sheet with the panel schedules ({sch['facts'].get('sheet_number')})"))
        for m in mark.get("matches") or []:
            for src in ((v.E.get(m["id"]) or {}).get("sources") or [])[:3]:
                if src.get("sheet_id") and not any(p["sheet_id"] == src["sheet_id"] for p in pages):
                    pages.insert(0, page(v, src["sheet_id"], [src.get("bbox_norm")], f"{name} is printed here", pad=0.12,
                                         min_w=0.35, min_h=0.3))
        out = {"status": "partial", "query": query, "want": want or "rows", "matched_by": "name", "asked_name": name,
               "schedules": [], "panel_schedules_in_record": [f"{x['facts'].get('title')} ({x['facts'].get('sheet_number')})"
                                                              for x in found],
               "mark": {k: mark.get(k) for k in ("status", "matches") if k in mark},
               "conflicts": [], "near_keys": [], "sources": mark.get("sources") or [],
               "missing": [f"no schedule in the record is titled {name}; the panel schedules it holds are listed"],
               "looked_in": _SCHED_COVERAGE, **_state(v)}
        return _with_relevant(out, pages)
    rows_only = {}
    if item:
        got = _item_lookup(v, query)
        rows_only = got[3] if got else {}
    views = [_schedule_view(v, s, want, only_rows=set(rows_only[s["id"]]) if s["id"] in rows_only else None)
             for s in found[:6]]
    for s, x in zip(found[:6], views):
        # a keynote legend shared by the sheet's views: each row with the views its tags are drawn in, and only the
        # rows drawn in the view the question names
        view_split(v, s, x, query)
    for x in views if rows_only else []:
        x["only_rows_of_this_item"] = item      # the rows of a broader schedule that are this item, not the schedule
    asked_doors = []
    if item:
        # "what lintel is over door A120H": the door's own row (its opening width, remarks) beside the item's schedule
        got = resolve.resolve_doors(_kind(v, "opening"), query)
        for d in got["doors"][:4] if got.get("how") in ("exact", "list") else []:
            rws = [_row_view(v, lk["to"]) for lk in v.outs(d["id"], "defined_by", "row")][:1]
            asked_doors.append({"mark": d["label"], "row": rws[0] if rws else None,
                                **({"opening_kind": d["facts"]["opening_kind"]} if d["facts"].get("opening_kind") else {})})
    out = {"status": "ok", "query": query, "want": want or "rows", "matched_by": how, "schedules": views,
           **({"item_type": item, **_item_context(v, item, mentions_too=False)} if item else {}),
           **({"doors_asked": asked_doors} if asked_doors else {}),
           "total_rows": sum(x["row_count"] for x in views),
           "conflicts": [c for x in views for c in x["conflicts"]], "near_keys": [t for x in views for t in x["near_keys"]],
           "sources": [x["source"] for x in views if x.get("source")] + [r["source"] for x in views for r in x["rows"][:6] if r.get("source")],
           "looked_in": _SCHED_COVERAGE, **_state(v)}
    if item:
        # the item's rows on every other schedule (the electrical connection schedule's water heater row beside the
        # plumbing schedule's), and each mark's rows on every schedule: gathered before the question is answered
        shown = {rid for s in found[:6] for rid in (rows_only.get(s["id"]) if s["id"] in rows_only else s["facts"].get("row_ids") or [])}
        across = items_across_schedules(v, query, item, shown)
        if across and (across["rows"] or any(len({r.get("schedule") for r in it["rows"] + it.get("named_in", [])
                                                   + it.get("served_by", [])}) > 1 or it.get("linked") for it in across["items"])):
            out["across_schedules"] = across
            out["sources"] += [r["source"] for r in across["rows"][:6] if r.get("source")]
    named = rows_naming_tokens(v, query, [s for s in found[:6]])
    if named:
        # the question names a model / catalog number a row prints ("the Kohler K-2214 lavatory"): that row first
        out["rows_asked"] = named
    hw_sched = [s for s in found if s["facts"].get("kind") == "hardware"]
    if hw_sched or any(x.get("hardware_sets") for x in views):
        out["hardware_set_contents"] = [{"set": e["label"], "schedules": [v.label(lk["to"]) for lk in v.outs(e["id"], "defined_by")][:3],
                                         "specification": [v.label(lk["to"]) for lk in v.outs(e["id"], "specified_in")][:2]}
                                        for e in _kind(v, "hardware_set")][:20]
    if how.startswith("sheet"):
        out["sheets_named"] = [v.number.get(k, k) for k in named_sheets_in(v, query)]
        out["say"] = (f"The schedules printed on {', '.join(out['sheets_named'])} (that sheet's own tables; no other "
                      "sheet's schedule stands in for them).")
    mism = [m for x in views for m in x.get("mark_mismatches") or []]
    if mism:
        out["mark_mismatches"] = mism[:12]
    missing = []
    for x in views:
        if x.get("row_count_check"):
            missing.append(x["row_count_check"]["say"])
    if len(found) > 6:
        missing.append(f"{len(found) - 6} more schedules match; name the one you mean")
    if any(x.get("low_confidence") for x in views):
        missing.append("the plan index read a table with low confidence: check its rows against the sheet")
    if any(x["kind"] == "panel" for x in views):
        # a panel's header (voltage, mains, bus, AIC) is printed above its circuit rows and is not a row: the region read
        out.setdefault("missing", []).append("the panel header (voltage, mains, bus rating, AIC) is not a schedule row: "
                                             "read it from the table's region")
    if missing:
        out["status"] = "partial"
        out.setdefault("missing", []).extend(missing)
    if out.get("missing"):
        out["status"] = "partial"
        _with_relevant(out, [x["region"] for x in views])
    return out


# ── counts on the plans ─────────────────────────────────────────────────────

_COUNT_COVERAGE = ["takeoff conditions on the canvas and their quantities", "printed tags of the marks on the plans "
                   "(the record's drawn tags; untagged symbols are not counted)", "room links of the tags"]


_TRADE_DISCIPLINE = (("plumbing", r"\bplumbing\b|\bwater\s+closets?|\blavator|\burinals?|\bsinks?\b|\bdrains?\b|\bfixtures?\s+on\s+the\s+sanitary"),
                     ("electrical", r"\belectrical\b|\blight(?:ing|s)?\b|\bluminaires?\b|\breceptacles?\b|\boutlets?\b|\bswitch|\bpower\b|\bpendants?\b|\bchandeliers?\b"),
                     ("mechanical", r"\bmechanical\b|\bhvac\b|\bdiffusers?\b|\bgrilles?\b|\bregisters?\b|\bair\s+devices?\b"),
                     ("fire_protection", r"\bsprinkler|\bfire\s+protection\b"),
                     ("telecommunications", r"\bdata\b|\btelecom|\btechnology\b"))


_GENERAL_TITLE = re.compile(r"\b(?:TITLE|COVER|GENERAL\s+(?:INFO|NOTES|INFORMATION)|SYMBOLS?|LEGENDS?|INDEX|ABBREVIATIONS?|"
                            r"LIFE\s+SAFETY|CODE\s+(?:PLAN|ANALYSIS|SUMMARY)|SHEET\s+INDEX)\b", re.I)


def count_sheets(v: _View, query: str) -> tuple[list[str], str]:
    """The plan sheets a count ask points at: the trade's discipline, the levels it names, new work over demolition
    (unless it asks for demolition), and the plan named by its title words ("sanitary plan"). (sheet keys, why)."""
    q = str(query or "")
    disc = next((d for d, rx in _TRADE_DISCIPLINE if re.search(rx, q, re.I)), None)
    levels = resolve.levels_named(q)
    demo = bool(re.search(r"\bdemo(?:lition)?\b|\bexisting\s+to\s+be\s+removed\b", q, re.I))
    cand = [e for e in _kind(v, "sheet") if not e["facts"].get("superseded_by")
            and (disc is None or e["facts"].get("discipline") == disc)
            and e["facts"].get("sheet_type") not in ("details", "schedules_and_diagrams", "general")
            and (e["facts"].get("role") == "demolition") == demo]
    if levels:
        cand = [e for e in cand if set(e["facts"].get("levels") or []) & set(levels)]
    words = [w for w in re.findall(r"\b([A-Za-z]{4,})\s+plan\b", q) if w.lower() not in ("floor", "plumbing", "electrical",
                                                                                          "mechanical", "second", "first", "third", "this")]
    if words:
        titled = [e for e in cand if any(w.upper() in _sheet_titles(v, e["key"]) for w in words)]
        cand = titled or cand
    if disc is None and not levels and not words:
        return [], ""
    why = " / ".join(x for x in (disc.replace("_", " ") if disc else "", ", ".join(levels), "demolition" if demo else "new work",
                                  ", ".join(w.lower() + " plan" for w in words)) if x)
    return [e["key"] for e in sorted(cand, key=lambda e: e["facts"].get("number") or "~")][:6], why


_ON_SHEET_BEFORE = re.compile(r"\b(?:on|in|from|of|at)\s+(?:the\s+)?(?:sheet|drawing|plan|page)?\s*#?\s*$", re.I)
_MARK_SHAPE = re.compile(r"^[A-Z]{1,5}[-.]?\d{1,3}[A-Z]{0,3}$")
_COUNT_STOP = {"HOW", "MANY", "ARE", "THERE", "THE", "SHEET", "PLAN", "PLANS", "ON", "IN", "WHAT", "COUNT", "NUMBER", "TOTAL",
               "OF", "IS", "DOES", "SHOW", "SHOWN", "DRAWN", "PER", "FLOOR", "LEVEL", "TYPE", "MARK", "TAG", "TAGS", "ALL",
               "THIS", "THAT", "SHEETS", "DRAWING", "DRAWINGS"}


def sheets_named(v: _View, query: str) -> list[str]:
    """The sheets a count names outright ("on P-101", "sheet E2.1", "in P.1"): their keys in the set, in order."""
    q = str(query or "")
    out = []
    for row in _named_sheets(v, q, {}):
        if not row.get("in_set") or not row.get("sheet_id"):
            continue
        at = q.upper().find(row["sheet"])
        if at >= 0 and (_ON_SHEET_BEFORE.search(q[:at]) or re.search(r"\bsheets?\s*$", q[:at], re.I)):
            from .inventory import sheet_key
            key = sheet_key(row["sheet"])
            same = [e["key"] for e in _kind(v, "sheet") if not e["facts"].get("superseded_by")
                    and sheet_key(e["facts"].get("number")) == key]
            for sid in [row["sheet_id"], *same]:
                if sid not in out:
                    out.append(sid)
    return out


def _split_marks(text) -> list[str]:
    """A schedule mark cell as its marks ("WC-1LA WC-1RA WC-1R", "L-1, L-2" → each; "UR-1 ADA" stays one mark)."""
    raw = " ".join(str(text or "").upper().replace("—", "-").replace("–", "-").split())
    parts = [p for p in re.split(r"[\s,/&]+|\bAND\b", raw) if p]
    if len(parts) > 1 and sum(bool(_MARK_SHAPE.match(p)) for p in parts) >= 2:
        return [p for p in parts if _MARK_SHAPE.match(p)]
    return [raw] if raw else []


def _sheet_text_boxes(v: _View, sid: str) -> list:
    """Boxes on a sheet whose printed text is a table, legend or note, not a plan instance: schedule rows, legend
    entries, keynotes and general notes the record read there."""
    out = []
    for e in v.E.values():
        if e["kind"] not in ("row", "legend", "note", "schedule"):
            continue
        for s in e.get("sources") or []:
            if s.get("sheet_id") == sid and s.get("bbox_norm"):
                out.append(s["bbox_norm"])
    return out


def _within(box, region, pad=0.002) -> bool:
    cx, cy = (box[0] + box[2]) / 2, (box[1] + box[3]) / 2
    return region[0] - pad <= cx <= region[2] + pad and region[1] - pad <= cy <= region[3] + pad


# the schedules that define a mark (one row per type, a whole-project QTY); a ceiling or room schedule's per-room QTY
# and a reference table are not a mark's total
_DEFINING_KINDS = {"plumbing_fixture", "lighting_fixture", "mechanical_equipment", "air_distribution", "door", "window",
                   "equipment", "electrical_equipment", "toilet_accessory", "fire_sprinkler"}


def _scheduled_qty(v: _View, mark: str) -> list[dict]:
    """The rows of the schedules that define a mark, with their quantity column when the schedule prints one (the
    same schedule printed on several sheets once)."""
    key = canonical(mark)
    out, seen = [], set()
    for r in _kind(v, "row"):
        f = r["facts"]
        split = _split_marks(f.get("key"))
        if key not in [canonical(m) for m in split] and canonical(f.get("key")) != key:
            continue
        sched = v.E.get(f.get("schedule") or "") or {}
        if (sched.get("facts") or {}).get("kind") not in _DEFINING_KINDS:
            continue
        cells = f.get("cells") or {}
        qty = next(((c, val) for c, val in cells.items() if _QTY_COL.search(str(c)) and str(val).strip()), None)
        same = (canonical((sched.get("facts") or {}).get("title")), canonical(f.get("key")), qty[1] if qty else "")
        if same in seen:
            continue
        seen.add(same)
        n = _num(qty[1]) if qty and len(split) <= 1 else None     # one quantity for several marks is not this mark's
        desc = next((str(val) for rx in (r"DESCRIPTION", r"FIXTURE|ITEM|^TYPE$") for c, val in cells.items()
                     if re.search(rx, str(c), re.I) and str(val).strip() and not _MARK_SHAPE.match(str(val).strip())), "")
        out.append({"schedule": (sched.get("facts") or {}).get("title") or sched.get("label"),
                    "kind": (sched.get("facts") or {}).get("kind"),
                    **({"description": desc[:80]} if desc else {}),
                    "sheet": (sched.get("facts") or {}).get("sheet_number") or v.number.get((r.get("sheet_ids") or [""])[0], ""),
                    "row": f.get("key"), **({"qty_column": qty[0], "qty_printed": qty[1]} if qty else {}),
                    **({"qty": n} if n is not None else {})})
    return out[:4]


_TYPICAL_VIEW = re.compile(r"\bTYP(?:ICAL)?\b\.?", re.I)
ELEVATION_ASK = re.compile(r"\belevations?\b", re.I)


def _type_labels(v: _View, sid: str) -> list:
    """The boxes of the type tags a type view prints on a sheet ("6 WINDOW TYPES": W1, W2, W3 under each type): the
    types' definition, never a counted instance."""
    return [s["bbox_norm"] for e in _kind(v, "code") if e["facts"].get("type_views")
            for s in e.get("sources") or [] if s.get("via") == "type_view_label" and s.get("sheet_id") == sid
            and s.get("bbox_norm")]


def _sheet_view_columns(v: _View, sid: str) -> list[dict]:
    """The titled views read on a sheet (facts.views_read) with their regions (details.view_columns)."""
    from .details import view_columns
    vr = ((v.E.get(f"sheet:{sid}") or {}).get("facts") or {}).get("views_read") or []
    vws = [{"title": x.get("title") or "", "ref": x.get("ref") or "", "bbox": x["bbox"], "label": x.get("view") or x.get("title") or "",
            "detail": x.get("detail") or ""}
           for x in vr if isinstance(x.get("bbox"), list) and len(x["bbox"]) == 4]
    return view_columns(vws) if vws else []


_ALTERNATE = re.compile(r"\b(?:BID\s+)?ALT(?:ERNATE)?\.?\s*(?:NO\.?\s*|#\s*)?\d{1,2}\b", re.I)


def _view_alternates(v: _View, cols: list[dict], label: str) -> dict:
    """{"view_prints": ["ALTERNATE #1"]} when the titled view's callouts print a bid alternate: said beside its count,
    never applied to the tags (which items the alternate covers is the drawing's to show)."""
    c = next((c for c in cols if c.get("label") == label), None)
    d = v.E.get((c or {}).get("detail") or "") or {}
    alts = list(dict.fromkeys(" ".join(m.group(0).upper().split()) for x in (d.get("facts") or {}).get("callouts") or []
                              for m in _ALTERNATE.finditer(str(x.get("text") or ""))))
    return {"view_prints": alts[:3]} if alts else {}


def type_view_codes(v: _View, query: str) -> list[dict]:
    """The codes titled "<ITEM> TYPES" views define for the item a question names ("count the windows by type" → W1,
    W2, W3 of 6/A-202 WINDOW TYPES), in printed order; [] when the question names no such item."""
    words = set()
    for w in re.findall(r"[a-z]+", str(query or "").lower()):
        w = w[:-3] + "y" if w.endswith("ies") else w[:-1] if w.endswith("s") and not w.endswith("ss") else w
        words.add({"wall": "partition", "louvre": "louver", "storefronts": "storefront"}.get(w, w))
    if re.search(r"\bstore\s*fronts?\b", str(query or ""), re.I):
        words.add("storefront")
    out = [e for e in _kind(v, "code") if e["facts"].get("type_views") and e["facts"].get("type_item")
           and set(str(e["facts"]["type_item"]).split()) <= words]
    return sorted(out, key=lambda e: (re.sub(r"\d+", lambda m: m.group(0).zfill(4), e["key"]), e["id"]))


_NOT_INSTANCE_SHEETS = {"details": "a details sheet: a type tag in a detail or section names the type it shows, not "
                                   "another instance", "schedules_and_diagrams": "a schedules sheet",
                        "general": "a general sheet"}
DEMO_ASK = re.compile(r"\bdemo(?:lition)?\b|\bexisting\s+to\s+be\s+removed\b", re.I)
DEMO_VIEW = r"\bDEMO(?:LITION)?\b"


def type_view_ask(project_id: str, query: str, project_dir: Path | None = None) -> list[str] | None:
    """For a count the words send to a schedule ("how many W2 windows", "how many windows are there") in a set whose
    item types a drawn types view defines and no schedule does: the type marks it names ([] when it names the item
    only, count_facts resolves them); None when no type-view code answers it."""
    try:
        v = _View(_record(project_id, project_dir))
    except Exception:   # noqa: BLE001 - no record: the words decide
        return None
    typed = type_view_codes(v, query)
    named = [t for t in re.findall(r"(?<![\w-])([A-Z]{1,3}-?\d{1,3}[A-Z]?)(?![\w-])", str(query or "").upper())
             if (v.E.get(f"code:{canonical(t)}") or {}).get("facts", {}).get("type_views")]
    if named:
        return list(dict.fromkeys(named))
    return [] if typed else None


def type_code_sheets(v: _View, query: str, codes: list[dict]) -> tuple[list[str], str, list[dict]]:
    """The sheets a count of type-view codes reads when the question names none: every current plan or elevation sheet
    that prints their tags outside the type views, kept to the sheets printing them in elevation views when it asks
    for the elevations; demolition views and sheets left out unless it asks for demolition. Detail, schedule and
    general sheets that print the tags are listed apart (a tag in a detail names the type, not an instance).
    (sheet keys, why, [{sheet, tags, why}] not counted)."""
    elev = bool(ELEVATION_ASK.search(str(query or "")))
    demo = bool(DEMO_ASK.search(str(query or "")))
    out, apart = [], defaultdict(int)
    for e in codes:
        f = e["facts"]
        placed = [(x.get("sheet_id"), x.get("view") or "") for x in f.get("drawn_in_views") or []] + \
            [(x.get("sheet_id"), "") for x in f.get("drawn_outside_views") or []]
        if not placed:
            placed = [(s.get("sheet_id"), "") for s in e.get("sources") or [] if s.get("via") == "drawn_tag"]
        for sid, view in placed:
            sf = (v.E.get(f"sheet:{sid}") or {}).get("facts") or {}
            if not sid or sf.get("superseded_by"):
                continue
            if view and bool(re.search(DEMO_VIEW, view, re.I)) != demo or not view and (sf.get("role") == "demolition") != demo:
                continue
            if elev and not ELEVATION_ASK.search(view):
                continue
            if sf.get("sheet_type") in _NOT_INSTANCE_SHEETS:
                apart[sid] += 1
                continue
            if sid not in out:
                out.append(sid)
    out.sort(key=lambda s: v.number.get(s, s))
    not_counted = [{"sheet": v.number.get(sid, sid), "sheet_id": sid, "tags": n,
                    "why": _NOT_INSTANCE_SHEETS[((v.E.get(f"sheet:{sid}") or {}).get("facts") or {}).get("sheet_type")]}
                   for sid, n in sorted(apart.items(), key=lambda kv: v.number.get(kv[0], kv[0]))]
    defs = list(dict.fromkeys(f"{x['view']} ({x['sheet']})" if x["sheet"] not in x["view"] else x["view"]
                              for e in codes for x in e["facts"].get("type_views") or []))
    why = (f"the sheets printing the {', '.join(e['label'] for e in codes[:8])} tags"
           + (" in elevation views" if elev else "") + (f", types defined by {'; '.join(defs[:3])}" if defs else ""))
    return out[:12], why, not_counted


def printed_tag_counts(v: _View, marks: list[str], sheet_ids: list[str], views: str = "",
                       skip_typical: bool = False, not_views: str = "") -> dict:
    """Printed tag occurrences of each mark on each sheet asked, from the facts block's per-sheet mark tokens: plain
    tags only (a mark inside a schedule row, legend entry or note on the same sheet, or named in a sentence, is not a
    plan instance); variants printed with a suffix kept apart (WC-1 → WC-1LA, WC-1R); a tag glued to a neighbouring
    word, and a prefix printed without its number, reported as such. {} when the record has no mark tokens (built
    before they were read)."""
    block = ((v.r.get("parts") or {}).get("plans") or {}).get("facts") or {}
    pm = block.get("printed_marks")
    if pm is None:
        return {}
    known = {canonical(e["key"].split("@")[0]) for e in _kind(v, "code")}
    for r in _kind(v, "row"):
        known |= {canonical(m) for m in _split_marks(r["facts"].get("key"))}
    skip = {sid: _sheet_text_boxes(v, sid) for sid in sheet_ids}
    labels = {sid: _type_labels(v, sid) for sid in sheet_ids}
    cols_of = {sid: _sheet_view_columns(v, sid) for sid in sheet_ids} \
        if views or not_views or skip_typical or any(labels.values()) else {}
    asked = {canonical(m) for m in marks}
    out = []
    for mark in marks:
        key = canonical(mark)
        word = re.fullmatch(r"([A-Z]{1,5}\d{1,3})([A-Z]{3,4})", key)      # UR-1ADA: UR-1 with ADA printed under it
        base = canonical(mark.split()[0]) if " " in mark.strip() else (word.group(1) if word else "")
        letters = (re.match(r"[A-Z]+", key) or [""])[0] if key else ""
        row = {"mark": mark, "on_sheets": [], "total": 0}
        for sid in sheet_ids:
            toks = pm.get(sid) or {}
            excluded = {"schedule_legend_or_note": 0, "in_a_sentence": 0, "type_view_label": 0}

            def take(boxes, into):
                for b in boxes:
                    if any(_within(b, r) for r in labels[sid]):
                        excluded["type_view_label"] += 1     # the type view's own label: its definition
                    elif b[4] == "s":
                        excluded["in_a_sentence"] += 1
                    elif any(_within(b, r) for r in skip[sid]):
                        excluded["schedule_legend_or_note"] += 1
                    elif not any(abs(b[0] - c[0]) < 0.002 and abs(b[1] - c[1]) < 0.002 for c in into):
                        into.append(b)
            counted, variants, glued = [], {}, []
            take((toks.get(key) or {}).get("at") or [], counted)
            via_base = False
            if not counted and base and toks.get(base):
                take(toks[base]["at"], counted)        # "UR-1 ADA" printed as UR-1 with ADA on the line under it
                via_base = bool(counted)
            for k, t in toks.items():
                if k in (key, base) or k.startswith("~") or not key:
                    continue
                if k.startswith(key) and k[len(key):].isalpha() and len(k) - len(key) <= 3 and k not in asked:
                    got = []
                    take(t["at"], got)
                    if got:
                        variants[t["p"]] = len(got)
                elif len(key) >= 3 and len(letters) >= 2 and k.endswith(key) and k[:-len(key)].isalpha() \
                        and len(k) - len(key) >= 2 and k not in known:
                    got = []
                    take(t["at"], got)
                    if got:
                        glued.append({"printed": t["p"], "count": len(got)})
                        counted += got
            dangling = (toks.get("~" + letters) or {}) if letters else {}
            per_view, typical, outside = defaultdict(int), defaultdict(int), 0
            if cols_of.get(sid):
                # each tag in the titled view that holds it (details.view_of): kept to the views asked ("on the
                # elevations"); a view titled TYP. / TYPICAL repeats a condition drawn elsewhere: listed, not added
                from .details import view_of
                kept = []
                for b in counted:
                    c = view_of(b[:4], cols_of[sid])
                    if c is None:
                        if views:
                            excluded["outside_the_views_asked"] = excluded.get("outside_the_views_asked", 0) + 1
                            continue
                        outside += 1
                    elif views and not re.search(views, c["title"], re.I):
                        excluded["other_views"] = excluded.get("other_views", 0) + 1
                        continue
                    elif not_views and re.search(not_views, c["title"], re.I):
                        excluded["views_not_asked"] = excluded.get("views_not_asked", 0) + 1
                        continue
                    elif skip_typical and _TYPICAL_VIEW.search(c["title"]):
                        typical[c["label"]] += 1
                        excluded["typical_view"] = excluded.get("typical_view", 0) + 1
                        continue
                    else:
                        per_view[c["label"]] += 1
                    kept.append(b)
                counted = kept
            item = {"sheet": v.number.get(sid, sid), "sheet_id": sid, "tags": len(counted)}
            if per_view:
                item["in_views"] = [{"view": k, "tags": n, **_view_alternates(v, cols_of[sid], k)} for k, n in per_view.items()]
                if outside:
                    item["outside_titled_views"] = outside
            if typical:
                item["typical_views"] = [{"view": k, "tags": n, "note": "a typical view repeating a condition drawn "
                                          "elsewhere: its tags are not added"} for k, n in typical.items()]
            if variants:
                item["variants"] = variants
            if glued:
                item["glued_to_text"] = glued
            if via_base:
                item["printed_as"] = toks[base]["p"]
            if dangling.get("at"):
                item["unread_prefix"] = {"printed": dangling.get("p"), "count": len(dangling["at"])}
            if any(excluded.values()):
                item["not_counted"] = {k: c for k, c in excluded.items() if c}
            if counted:
                item["boxes"] = [b[:4] for b in counted[:12]]
            if (toks.get(key) or {}).get("p") and "printed" not in row:
                row["printed"] = toks[key]["p"]
            item["_boxes"] = {(sid, round(b[0], 3), round(b[1], 3)) for b in counted}
            row["on_sheets"].append(item)
            row["total"] += len(counted)
        row["variants_total"] = sum(sum((x.get("variants") or {}).values()) for x in row["on_sheets"])
        row["scheduled"] = _scheduled_qty(v, mark)
        tf = (v.E.get(f"code:{key}") or {}).get("facts") or {}
        if tf.get("type_views"):
            row["type_view"] = "; ".join(f"{x['view']}" + ("" if x["sheet"] in x["view"] else f" ({x['sheet']})")
                                         for x in tf["type_views"][:3])
            if tf.get("type_description"):
                row["type_description"] = tf["type_description"]
            if tf.get("type_dimensions"):
                row["type_dimensions"] = tf["type_dimensions"]
        out.append(row)
    # one printed tag read for two marks (UR-1 under UR-1ADA and UR1 in another schedule): counted once, under the first
    seen = {}
    for row in out:
        boxes = set().union(*[x.pop("_boxes") for x in row["on_sheets"]]) if row["on_sheets"] else set()
        if boxes and all(b in seen for b in boxes):
            row["same_tags_as"] = seen[next(iter(boxes))]
        for b in boxes:
            seen.setdefault(b, row["mark"])
    return {"by_mark": out, "sheets_read": list(dict.fromkeys(v.number.get(s, s) for s in sheet_ids if s in pm)),
            "sheets_without_text": [v.number.get(s, s) for s in sheet_ids if s not in pm]}


# the conventional mark prefixes of a thing named in words (industry abbreviations, not one set's marks): a schedule row
# that never prints the thing's name ("FD-1 | SIOUX CHIEF 842") still answers "how many floor drains"
THING_PREFIXES = (
    (r"\bwater\s+closets?|\btoilets?\b", ("WC", "P")), (r"\blavator", ("L", "LAV", "LV")), (r"\burinals?", ("UR", "U")),
    (r"\bmop\s+(?:sinks?|basins?)|\bservice\s+sinks?", ("MS", "MB", "SS")), (r"\bfloor\s+drains?", ("FD",)),
    (r"\bfloor\s+sinks?", ("FS",)), (r"\broof\s+drains?", ("RD",)), (r"\bover\s*flow\s+drains?", ("OD", "ORD")),
    (r"\bhose\s+bibbs?|\bwall\s+hydrants?", ("HB", "WH")), (r"\bclean\s*outs?", ("CO", "FCO", "WCO", "GCO")),
    (r"\bdrinking\s+fountains?|\bwater\s+coolers?|\bbottle\s+fillers?", ("DF", "EWC", "BF")),
    (r"\b(?:kitchen\s+)?sinks?\b", ("S", "SK", "KS")), (r"\bshowers?\b", ("SH", "SHR")),
    (r"\bwater\s+heaters?", ("WH", "EWH", "ETWH", "GWH")), (r"\bexhaust\s+fans?", ("EF",)),
    (r"\bdiffusers?|\bsupply\s+(?:air\s+)?(?:grilles?|registers?)", ("SD", "SA", "CD", "LD", "S")),
    (r"\breturn\s+(?:air\s+)?(?:grilles?|registers?)", ("RG", "RR", "RA", "R")),
    (r"\bexhaust\s+(?:grilles?|registers?)", ("EG", "ER", "E")), (r"\brooftop\s+units?|\brtus?\b", ("RTU",)),
    (r"\bunit\s+heaters?", ("UH",)), (r"\bfan\s+coils?", ("FC", "FCU")), (r"\bvav\b", ("VAV",)),
)


def concept_rows(query: str, rows: list[dict]) -> list[dict] | None:
    """For an item the concept map knows ("exit signs", "cleanouts"), only the schedule rows that print it in one of
    its spellings (EXIT, CO, FCO): a schedule none of whose rows names it (a parking SIGN SCHEDULE for exit signs) is
    not that item's schedule. None when the question names no countable concept."""
    from .concepts import find as _concepts_in
    named = [x for x in _concepts_in(query) if x["countable"]]
    if not named or not rows:
        return None
    from .callouts import _form_rx
    forms = [named[-1]["said"], *named[-1]["printed"]]
    rx = re.compile("|".join(f"(?:{f})" for f in (_form_rx(x) for x in forms) if f), re.I)
    return [r for r in rows if rx.search(" ".join(str(x) for x in (r["facts"].get("cells") or {}).values()))]


def _count_marks_for(v: _View, query: str, sheet_ids=()) -> list[str]:
    """The marks a count names by what they are ("how many water closets on P-101"): the matching schedule's rows
    (split when one row prints several marks), narrowed to the rows that name the thing asked when any do."""
    from .inventory import sheet_key
    on = {sheet_key(v.number.get(s, s)) for s in sheet_ids}
    known = {canonical(e["key"].split("@")[0]) for e in _kind(v, "code")} | \
        {canonical(m) for r in _kind(v, "row") for m in _split_marks(r["facts"].get("key"))}
    named = [t for t in re.findall(r"(?<![\w-])([A-Z]{1,5}-?\d{1,3}[A-Z]{0,3})(?![\w-])", str(query or "").upper())
             if canonical(t) in known and sheet_key(t) not in on]
    if named:
        return list(dict.fromkeys(named))       # the marks the question prints ("how many A1 on E101")
    typed = type_view_codes(v, query)
    if typed:
        # an item whose types a drawn "<ITEM> TYPES" view defines ("count the windows by type": W1, W2, W3)
        return [e["label"] for e in typed][:24]
    prefixes = next((pre for rx, pre in THING_PREFIXES if re.search(rx, str(query or ""), re.I)), ())
    found, _ = _schedules_for(v, query)
    words = [w[:-3] + "Y" if w.endswith("IES") else w[:-1] if w.endswith("S") and not w.endswith("SS") else w
             for w in re.findall(r"[A-Z]{3,}", str(query).upper()) if w not in _COUNT_STOP]
    rows = [v.E[rid] for s in found[:3] for rid in s["facts"].get("row_ids") or [] if rid in v.E]
    named = concept_rows(query, rows)
    if named is not None:
        rows = named
        words = [] if rows else words
    if words:
        # the rows that name the thing asked: the whole phrase ("WATER CLOSET") first, else the most of its words
        def score(r):
            text = " ".join(str(x) for x in (r["facts"].get("cells") or {}).values()).upper()
            return (2 * len(words) if re.search(r"\b" + r"S?\W+".join(map(re.escape, words)), text) else 0) + \
                sum(bool(re.search(r"\b" + re.escape(w), text)) for w in words)
        scored = [(score(r), r) for r in rows]
        best = max((sc for sc, _ in scored), default=0)
        by_prefix = [r for r in rows if prefixes and any(re.fullmatch(p + r"\d{1,3}[A-Z]{0,3}", canonical(m))
                                                        for m in _split_marks(r["facts"].get("key")) for p in prefixes)]
        rows = by_prefix if by_prefix and best < 2 * len(words) else [r for sc, r in scored if sc == best] if best else \
            ([] if prefixes else rows)
    marks = []
    if prefixes and not rows:
        # no schedule row for it: the marks of that prefix printed on the sheets asked
        pm = (((v.r.get("parts") or {}).get("plans") or {}).get("facts") or {}).get("printed_marks") or {}
        for sid in sheet_ids:
            for k, t in (pm.get(sid) or {}).items():
                if any(re.fullmatch(p + r"\d{1,3}[A-Z]{0,3}", k) for p in prefixes) and t["p"] not in marks:
                    marks.append(t["p"])
    for r in rows:
        for m in _split_marks(r["facts"].get("key")):
            if (_MARK_SHAPE.match(m) or re.match(r"^[A-Z]{1,5}-?\d{1,3}[A-Z]{0,3}\s[A-Z]{2,4}$", m)) and m not in marks:
                marks.append(m)
    return marks[:24]


_KIND_DISCIPLINE = {"plumbing_fixture": "plumbing", "lighting_fixture": "electrical", "electrical_equipment": "electrical",
                    "mechanical_equipment": "mechanical", "air_distribution": "mechanical", "door": "architectural",
                    "window": "architectural", "toilet_accessory": "architectural", "fire_sprinkler": "fire_protection"}


def _discipline_plans(v: _View, sid: str, kind: str = "") -> list[str]:
    """The current plan sheets of the discipline that draws a schedule's marks (else the sheet's own): a schedule's
    whole-project quantity is checked against them."""
    disc = _KIND_DISCIPLINE.get(kind or "") or resolved_of((v.E.get(f"sheet:{sid}") or {}).get("facts") or {}).get("discipline")
    return [e["key"] for e in _kind(v, "sheet") if disc and e["facts"].get("discipline") == disc
            and not e["facts"].get("superseded_by") and e["facts"].get("role") != "demolition"
            and e["facts"].get("sheet_type") not in ("details", "schedules_and_diagrams", "general")] or ([sid] if sid else [])


_OTHER_VIEW_KEYS = ("other_views", "outside_the_views_asked", "typical_view", "views_not_asked")


def _printed_summary(v: _View, printed: dict) -> dict:
    """count_facts' printed-tag part: per mark and sheet, the schedule's quantity beside it and any disagreement, the
    marks with no printed tag on the sheets asked (a symbol without text needs the symbol counter, never a guess)."""
    by_mark, checks, untagged, other_views = [], [], [], []
    for m in printed["by_mark"]:
        if m.get("same_tags_as"):
            same = next((b for b in by_mark if b["mark"] == m["same_tags_as"]), None)
            if same is not None:
                same.setdefault("also_listed_as", []).append(m["mark"])
            continue
        by_mark.append({k: m[k] for k in ("mark", "printed", "total", "variants_total", "on_sheets", "type_view",
                                          "type_description", "type_dimensions") if k in m}
                       | next(({"description": s["description"]} for s in m.get("scheduled") or [] if s.get("description")), {}))
        elsewhere = sum(int((x.get("not_counted") or {}).get(k) or 0) for x in m.get("on_sheets") or []
                        for k in _OTHER_VIEW_KEYS)
        if not m["total"] and not m["variants_total"] and elsewhere:
            # printed on the sheets asked, only in views other than the ones asked: said, never "no printed tag"
            other_views.append(f"{m['mark']} ({elsewhere} tag(s) printed only in other views)")
        elif not m["total"] and not m["variants_total"]:
            untagged.append(m["mark"])
        sched = m.get("scheduled") or []
        qtys = {x["qty"] for x in sched if "qty" in x}
        for s in sched:
            check = {"mark": m["mark"], "schedule": s.get("schedule"), "schedule_sheet": s.get("sheet"),
                     "row": s.get("row")}
            if "qty" in s:
                check.update({"scheduled_qty": s["qty"], "qty_column": s.get("qty_column"), "tags_on_sheets_asked": m["total"]})
                sids = _discipline_plans(v, m["on_sheets"][0]["sheet_id"] if m["on_sheets"] else "", s.get("kind"))
                whole = printed_tag_counts(v, [m["mark"]], sids)["by_mark"][0]["total"] if sids else 0
                if len(qtys) > 1:
                    # several schedules print different quantities for it (a total and per-area schedules): listed,
                    # never compared against one count
                    check["not_compared"] = "several schedules print different quantities for this mark"
                elif not whole:
                    check["not_compared"] = "no printed tag of it on the plans of its discipline to compare with"
                else:
                    check.update({"tags_on_all_plans_of_discipline": whole, "plans_checked": [v.number.get(x, x) for x in sids],
                                  "agrees": whole == s["qty"]})
                    if whole != s["qty"]:
                        check["disagreement"] = (f"the schedule's {s.get('qty_column') or 'quantity'} column prints "
                                                 f"{s['qty']:g} for {m['mark']}; the plans of its discipline print "
                                                 f"{whole} tag(s)")
            else:
                check["scheduled_qty"] = None
                check["note"] = "the schedule prints no quantity for this mark" + (
                    f" ({s['qty_column']}: {s['qty_printed']}, one value for several marks)" if s.get("qty_column") else "")
            checks.append(check)
    out = {"printed_count": by_mark, "schedule_check": checks, "printed_sheets_read": printed["sheets_read"],
           "meaning_printed_count": "printed tags of each mark on the sheets asked, as the record read their text: each "
                                    "printed tag is one tagged instance; schedule rows, legends, notes and sentences on "
                                    "the same sheet are not counted; a symbol drawn without a text tag is not in it"}
    if other_views:
        out["only_in_other_views"] = other_views
        out["only_in_other_views_say"] = (f"None of {', '.join(other_views)} is in the views asked on "
                                          f"{', '.join(printed['sheets_read']) or 'the sheets asked'}; they are printed in "
                                          "other views there.")
    if any(m.get("type_view") for m in by_mark):
        out["meaning_type_views"] = ("the types are defined by a drawn types view, not a schedule: its own labels are "
                                     "the definition and are not counted; tags in a view titled TYP. / TYPICAL repeat a "
                                     "condition drawn elsewhere and are listed apart, not added; the text beside each "
                                     "type is quoted as printed in its column of the types view")
    if untagged:
        out["untagged"] = untagged
        out["untagged_say"] = (f"No printed tag for {', '.join(untagged[:8])} on {', '.join(printed['sheets_read']) or 'the sheets asked'}: "
                               "the symbols there carry no text tag the record can read, so the count needs the symbol "
                               "counter (takeoff), not a guess.")
    return out


def _canvas_conditions(v, limit: int = 60) -> list[dict]:
    """Every takeoff condition the record holds from the canvas, with what it measured (value, unit, sheet)."""
    out = []
    for e in v.E.values():
        if e.get("kind") != "condition":
            continue
        measured = []
        for q in v.outs(e["id"], "measured_as"):
            qe = v.E.get(q["to"])
            if qe is not None:
                f = qe["facts"]
                sid = (qe.get("sheet_ids") or [""])[0]
                measured.append({"value": f.get("value"), "unit": f.get("unit"), "status": f.get("status"),
                                 "sheet": v.number.get(sid, sid)})
        out.append({"condition": e.get("label"), "measured": measured})
        if len(out) >= limit:
            break
    return out


def live_canvas_counts(project_id: str, ann: dict, query: str, *, project_dir: Path | None = None, limit: int = 60) -> list[dict]:
    """What the canvas holds right now (not the record's copy of it): per condition and sheet, the shapes drawn and
    their measure, on the sheets the ask names (else every sheet). M012A 2026-12-01: 15 AHU markers on the sheet read
    "nothing taken off" from the record, whose condition carried no sheet."""
    v = _View(_record(project_id, project_dir))
    named = set(sheets_named(v, query) or [])
    named |= {f"{s}#1" for s in list(named) if "#" not in s} | {s[:-2] for s in list(named) if s.endswith("#1")}
    conds = {c.get("id"): c for c in (ann or {}).get("conditions") or [] if isinstance(c, dict)}
    rows: dict = {}
    for sh in (ann or {}).get("shapes") or []:
        if not isinstance(sh, dict):
            continue
        sid = str(sh.get("sheet_id") or "")
        if named and sid not in named:
            continue
        c = conds.get(sh.get("condition_id")) or {}
        label = c.get("finish_tag") or c.get("name") or c.get("tag") or sh.get("label") or "(no condition)"
        r = rows.setdefault((label, sid), {"condition": label, "sheet": v.number.get(sid, v.number.get(sid.split("#")[0], sid)),
                                           "sheet_id": sid, "shapes": 0, "measure": c.get("measure_kind") or sh.get("measure_role"),
                                           "pending": 0})
        r["shapes"] += 1
        origin = sh.get("origin")
        if isinstance(origin, dict) and origin.get("reviewed") is False:
            r["pending"] += 1
    return sorted(rows.values(), key=lambda r: (r["sheet"], -r["shapes"]))[:limit]


def count_facts(project_id: str, query: str, *, marks=(), rooms: str = "", sheets=(), project_dir: Path | None = None) -> dict:
    """What is counted already: canvas conditions with their quantities for the marks asked, on the sheets the ask
    points at (its trade, level, new or demolition); else the printed tags the record holds (by sheet and room) and the
    offer to run the takeoff. Never a write, never a guess."""
    v = _View(_record(project_id, project_dir))
    named = sheets_named(v, query)
    if named:
        # "how many WC-1 on P-101": P-101 is the sheet, not a mark to count
        from .inventory import sheet_key
        nums = {sheet_key(v.number.get(s, s)) for s in named}
        marks = [m for m in marks or () if sheet_key(m) not in nums]
    # "how many data drops in training A126": a room number is where to count, never the mark counted
    as_rooms = [m for m in marks or () if f"room:{canonical(m)}" in v.E
                and not any(e["kind"] == "code" for e in _marks(v, m))]
    if as_rooms:
        marks = [m for m in marks if m not in as_rooms]
        rooms = " ".join([*([rooms] if rooms else []), *as_rooms])
    codes = []
    for m in marks or ():
        codes += [e for e in _marks(v, m) if e not in codes]
    if not codes:
        found, _ = _schedules_for(v, query)
        for s in found[:3]:
            rids = [rid for rid in s["facts"].get("row_ids") or [] if rid in v.E]
            only = concept_rows(query, [v.E[rid] for rid in rids])
            for rid in rids if only is None else [r["id"] for r in only]:
                key = canonical((v.E.get(rid) or {}).get("facts", {}).get("key"))
                for e in _kind(v, "code"):
                    if canonical(e["key"].split("@")[0]) == key and e not in codes:
                        codes.append(e)
    typed = [e for e in codes if e["facts"].get("type_views")] if codes else ([] if marks else type_view_codes(v, query))
    if typed and not codes:
        codes = list(typed)
    room_hits = resolve.resolve_rooms(_kind(v, "room"), rooms)["rooms"] if rooms else []
    room_ids = {e["id"] for e in room_hits}
    want_sheets, why_sheets = list(sheets or ()), "the sheets you named"
    if not want_sheets:
        # a sheet named outright ("on P-101") is the only sheet counted: never its neighbours or other disciplines
        want_sheets = named
    absent = None
    type_apart = []
    if not want_sheets and typed:
        # types a drawn types view defines: the sheets printing their tags (in elevation views when it asks for them)
        want_sheets, why_sheets, type_apart = type_code_sheets(v, query, typed)
    if not want_sheets:
        want_sheets, why_sheets = count_sheets(v, query)
        disc = next((d for d, rx in _TRADE_DISCIPLINE if re.search(rx, str(query or ""), re.I)), None)
        # a sheet that can show the trade's items carries a plan: a plan in its title or its view titles (a cover
        # titled with the project name, a general-information or symbols sheet cannot)
        plans = [sid for sid in want_sheets if not _GENERAL_TITLE.search(_sheet_titles(v, sid))
                 and (re.search(r"\bPLANS?\b", _sheet_titles(v, sid))
                      or ((v.E.get(f"sheet:{sid}") or {}).get("facts") or {}).get("view_titles"))]
        if disc and not plans:
            # the trade's plans are not in the set (a title or symbols sheet only carries its legend): said, never a
            # count asked of sheets that cannot show it
            held = defaultdict(int)
            for e in _kind(v, "sheet"):
                if not e["facts"].get("superseded_by"):
                    held[e["facts"].get("discipline") or "unknown"] += 1
            absent = {"discipline": disc, "sheets_held_by_discipline": dict(held),
                      "say": f"The uploaded set has no {disc.replace('_', ' ')} plan sheets"
                             + (f" ({', '.join(v.number.get(s, s) for s in want_sheets)} only carry titles, legends or "
                                "symbols)" if want_sheets else "")
                             + f"; the sheets it holds: " + ", ".join(f"{k.replace('_', ' ')} {n}" for k, n in
                                                                       sorted(held.items(), key=lambda x: -x[1]))
                             + ". The count would come from those plans; they are not uploaded."}
            want_sheets, why_sheets = [], ""
    want = set(want_sheets)
    # the marks to count by their printed tags: the ones asked (and the schedule's marks of the thing asked)
    tag_marks = [m.upper() for m in marks or ()] or _count_marks_for(v, query, want_sheets)
    # what the callouts state first ("(2) NEW SANITARY MANHOLES", "INSTALL 1 - SANITARY MANHOLE" at each station), on
    # the sheets named (else every current sheet: a civil item is not on the trade's floor plans); then printed tags
    callouts = {}
    if not marks and not typed:     # types a drawn types view defines are counted by their tags
        try:
            from .callouts import callout_counts
            on = list(sheets or ()) or named or (want_sheets if resolve.levels_named(query) else [])
            callouts = callout_counts(v, _dir(project_id, project_dir), query, on or None, allow_bare=not tag_marks)
        except Exception:   # noqa: BLE001 - the tag count and the takeoff offer still stand
            import logging
            logging.getLogger("spline").warning("count_facts: callout count failed", exc_info=True)
            callouts = {}
    other_status = {}
    if callouts and callouts.get("instances") and not any(
            x.get("qty") or x.get("station") or x.get("label") or x.get("rim") for x in callouts["instances"]):
        # callouts with no quantity, station or label ("PROP. C.O.", "EXISTING WALL CLEANOUT"): listed, never the
        # count; the tags and the takeoff offer decide
        other_status = {"item": callouts.get("item"), "status_asked": callouts.get("status_asked"),
                        "without_quantity_or_location": callouts["instances"][:12]}
        callouts = {}
    if callouts and not callouts.get("instances"):
        # callouts of the item with another status only ("TAP EXISTING MANHOLE" for new manholes): said, never a zero
        other_status = {k: callouts[k] for k in ("item", "status_asked", "by_status", "not_counted_other_status",
                                                 "unconfirmed") if callouts.get(k)}
        callouts = {}
    side = re.search(r"\b(north|south|east|west)(?:ern)?\s+(?:building\s+|exterior\s+)?elevations?\b", str(query or ""), re.I)
    view_ask = (rf"\b{side.group(1).upper()}\b.*\bELEVATIONS?\b" if side else
                r"\bELEVATIONS?\b" if ELEVATION_ASK.search(str(query or "")) else "")
    printed = printed_tag_counts(v, tag_marks, want_sheets, views=view_ask, skip_typical=bool(typed),
                                 not_views=DEMO_VIEW if typed and not DEMO_ASK.search(str(query or "")) else "") \
        if tag_marks and want_sheets and not callouts else {}
    canvas, elsewhere, tags = [], [], []
    for e in codes[:40]:
        for lk in v.ins(e["id"], "for_code", "condition"):
            cond = v.E[lk["from"]]
            for q in v.outs(cond["id"], "measured_as"):
                qe = v.E.get(q["to"])
                if qe is None:
                    continue
                f = qe["facts"]
                sid = (qe.get("sheet_ids") or [""])[0]
                item = {"mark": e["label"], "condition": cond["label"], "value": f.get("value"), "unit": f.get("unit"),
                        "status": f.get("status"), "sheet": v.number.get(sid, sid), "sheet_id": sid}
                (canvas if not want or sid in want else elsewhere).append(item)
        by_sheet = defaultdict(int)
        for s in e.get("sources") or []:
            if s.get("via") == "drawn_tag" and (not want or s.get("sheet_id") in want):
                by_sheet[v.number.get(s.get("sheet_id") or "", s.get("sheet_id"))] += 1
        in_rooms = defaultdict(int)
        for lk in v.outs(e["id"], "located_in", "room"):
            if not room_ids or lk["to"] in room_ids:
                in_rooms[v.label(lk["to"])] += 1
        if (by_sheet and not printed) or (in_rooms and room_ids):
            tags.append({"mark": e["label"], "tags_by_sheet": dict(by_sheet), "tags_in_rooms": dict(in_rooms),
                         "tags_total": e["facts"].get("drawn_tags_total")})
    sched_counts = []
    found, _ = _schedules_for(v, query)
    for s in found[:3]:
        view = _schedule_view(v, s)
        if view.get("totals"):
            sched_counts.append({"schedule": view["schedule"], "sheet": view["sheet"], "totals": view["totals"],
                                 "rows": [{"row": r["row"], "cells": r["cells"]} for r in view["rows"][:30]]})
    out = {"query": query, "marks": (tag_marks if printed else list(dict.fromkeys(e["label"] for e in codes[:40]))), "rooms": [e["label"] for e in room_hits],
           "sheets": list(dict.fromkeys(v.number.get(s, s) for s in want_sheets)), "sheets_why": why_sheets if want_sheets else "",
           "canvas": canvas, "canvas_on_other_sheets": elsewhere[:20], "printed_tags": tags,
           "scheduled_counts": sched_counts, "looked_in": _COUNT_COVERAGE, "sources": [], **_state(v)}
    if type_apart and printed:
        out["type_tags_not_counted_on"] = type_apart
    if absent:
        out["discipline_absent"] = absent
        out["say"] = absent["say"]
    if other_status:
        out["printed_callouts_other_status"] = other_status
    if callouts:
        out["printed_callouts"] = callouts
        out["sources"] = [{"sheet": s, "sheet_id": x.get("sheet_id"), "bbox_norm": x.get("bbox_norm"), "text": x.get("text")}
                          for x in callouts["instances"][:8] for s in (x.get("sheets") or [])[:1]]
    if printed:
        out.update(_printed_summary(v, printed))
    elif want_sheets and not tag_marks and not canvas and not callouts:
        # a thing with no mark (receptacles, sprinkler heads, untagged diffusers): never counted from the text
        out["untagged_say"] = (f"No schedule mark or printed tag names this on {', '.join(v.number.get(s, s) for s in want_sheets)}: "
                               "its symbols carry no text tag the record can read, so the count needs the symbol "
                               "counter (takeoff), not a guess.")
        out["untagged"] = ["(no mark)"]
    if room_ids and canvas:
        # the canvas counts are per sheet; which of them sit in the rooms asked is not in the record
        out["status"] = "partial"
        out["missing"] = ["the canvas counts are per sheet, not per room: which markers sit in "
                          + ", ".join(out["rooms"][:6]) + " needs the plan"]
        boxes = defaultdict(list)
        for e in room_hits:
            for s in e.get("sources") or []:
                if s.get("sheet_id") in want and s.get("bbox_norm"):
                    boxes[s["sheet_id"]].append(s["bbox_norm"])
        pages = [page(v, sid, bx, f"the rooms' tags on {v.number.get(sid, sid)}, the sheet counted", pad=0.08)
                 for sid, bx in boxes.items()]
        return _with_relevant(out, pages or room_pages(v, room_hits, ""))
    if canvas:
        out["status"] = "ok"
    elif callouts:
        # the count the drawings state, each instance with its station / label and sheets; nothing taken off yet
        out["status"] = "ok"
        out["composite"] = "printed_callouts"
        if callouts.get("unconfirmed") or callouts.get("also_printed_without_location") or callouts.get("partial"):
            out["status"] = "partial"
            out["missing"] = [m for m in (
                "some callouts do not print every word asked (unconfirmed): check them on the sheet"
                if callouts.get("unconfirmed") else "",
                "callouts printed without a station or label may be the same items" if callouts.get("also_printed_without_location") else "",
                "the bounded read stopped before every sheet was read" if callouts.get("partial") else "") if m]
    elif not codes and (held := _canvas_conditions(v)):
        # no mark was asked, and the canvas holds a takeoff: say what it holds, never "nothing is taken off" (flooring
        # trade check 2026-11-21: "which conditions does this project have?" read "the canvas has no takeoff
        # conditions" over eight measured ones)
        out["status"] = "ok"
        out["canvas_conditions"] = held
        out["say"] = (f"The canvas holds {len(held)} takeoff condition{'s' if len(held) != 1 else ''}; name a mark to "
                      "count it on a sheet.")
    else:
        out["status"] = "not_taken_off"
        out["say"] = "Nothing is taken off for this yet."
        out["missing"] = ["no takeoff condition on the canvas holds a count for this"
                          + (f" on {', '.join(out['sheets'])}" if out["sheets"] else "")]
        if out.get("untagged_say"):
            out["missing"].append(out["untagged_say"])
    if absent and not canvas and not callouts and not printed:
        # nothing to take off from: the trade's plans are not uploaded (never a takeoff offer on a title sheet)
        out.update(status="not_in_record", say=absent["say"], missing=[absent["say"]],
                   searched=["the uploaded sheets by discipline and plan views", *_COUNT_COVERAGE])
    return out


# ── sheets ──────────────────────────────────────────────────────────────────

_DISCIPLINES = {"architectural": r"\barch\w*\b|\bA-?sheets?\b", "structural": r"\bstruct\w*\b|\bS-?sheets?\b",
                "mechanical": r"\bmech\w*\b|\bhvac\b", "electrical": r"\belec\w*\b|\blighting\b|\bpower\b",
                "plumbing": r"\bplumb\w*\b",
                "fire_protection": r"\bfire\s+(?:protection|sprinkler|alarm)\b|\bsprinklers?\b|\bFP\b",
                "telecommunications": r"\btelecom\w*\b|\btechnology\b|\bdata\b|\blow\s+voltage\b",
                "general": r"\bgeneral\s+sheets?\b|\bcover\b|\bcode\s+sheets?\b|\bG-?sheets?\b",
                "civil": r"\bcivil\b|\bsite\s*work\b|\bC-?sheets?\b", "landscape": r"\blandscap\w*\b|\bL-?sheets?\b",
                "survey": r"\bsurvey\b", "life_safety": r"\blife\s+safety\b", "interiors": r"\binteriors?\b"}
_SHEET_REF = re.compile(r"(?<![\w/-])(?:\d{1,2}\s*/\s*)?((?:\d{1,4}[-. ])?[A-Z]{1,4}[-. ]?\d{1,3}(?:[.\-]\d{1,3}){0,2}[A-Z]{0,2})(?![\w-])")


def _sheet_entity_label(e: dict) -> str:
    return number_of(e["facts"]) or e["key"]


def _sheet_contents(v: _View, sid: str) -> dict:
    """What the record holds printed on one sheet: its view titles, its own schedules (title, kind, row count; the read
    tables after the titled ones), its legends and its abbreviation list, so "what's on A251A" is answered from that
    sheet alone."""
    f = (v.E.get(f"sheet:{sid}") or {}).get("facts") or {}
    scheds = [s for s in _kind(v, "schedule") if s["facts"].get("sheet") == sid
              and s["facts"].get("kind") not in _SHEET_ONLY_KINDS]
    scheds.sort(key=lambda s: (s["facts"].get("kind") == "reference_table", str(s["facts"].get("title") or "")))
    legends = defaultdict(int)
    for lg in _kind(v, "legend"):
        if sid in (lg.get("sheet_ids") or []):
            legends[lg["facts"].get("legend_title") or f"{lg['facts'].get('kind') or 'symbol'} legend"] += 1
    abbr = sum(1 for a in _kind(v, "abbreviation") if any(d.get("sheet") == sid for d in a["facts"].get("definitions") or []))
    out = {"views": (f.get("view_titles") or [])[:12],
           "schedules": [{"title": s["facts"].get("title") or "untitled table", "kind": s["facts"].get("kind"),
                          "rows": len(s["facts"].get("row_ids") or []),
                          **({"read_by": "grid"} if s["facts"].get("read_by") == "grid" else {})} for s in scheds[:20]],
           "legends": [{"legend": k, "entries": n} for k, n in sorted(legends.items())][:12]}
    if abbr:
        out["abbreviation_list_entries"] = abbr
    notes = sum(1 for n in _kind(v, "note") if sid in (n.get("sheet_ids") or []))
    if notes:
        out["notes"] = notes
    return out


def _sheet_notes(v: _View, sid: str, limit: int = 40) -> list[dict]:
    """The notes printed on one sheet, in the order they are numbered, each verbatim (to quote) with its source."""
    def order(n):
        k = str(n["facts"].get("key") or "")
        return (0, int(k), "") if k.isdigit() else (1, 0, k)
    out = []
    for n in sorted((n for n in _kind(v, "note") if sid in (n.get("sheet_ids") or [])), key=order)[:limit]:
        out.append({"number": n["facts"].get("key") or "", "heading": n["facts"].get("heading"),
                    "text": " ".join(str(n["facts"].get("text") or "").split())[:600], "quote_verbatim": True,
                    "source": v.src((n.get("sources") or [None])[0])})
    return out


_QUALIFIERS = (("zone", r"\bZONE\s*['\"‘’“”]?\s*([A-Z0-9]{1,3})\b"), ("area", r"\bAREA\s*['\"‘’]?\s*([A-Z0-9]{1,3})\b"),
               ("level", r"\bLEVEL\s+([0-9]{1,2}|[A-Z])\b"), ("phase", r"\bPHASE\s+([0-9IVX]{1,4}|[A-Z])\b"),
               ("part", r"\bPART\s+([0-9A-Z]{1,3})\b"), ("building", r"\bBUILDING\s+([0-9A-Z]{1,3})\b"),
               ("floor", r"\b(FIRST|SECOND|THIRD|FOURTH|FIFTH|GROUND|BASEMENT|1ST|2ND|3RD|4TH)\s+(?:FLOOR|LEVEL)\b"))


def _qualifier_conflict(printed: str, listed: str):
    """(qualifier, the sheet's value, the index's value) when the sheet's printed title / views and its drawing-index
    title name different values of one distinguishing qualifier (zone, area, level, phase, part, building, floor)."""
    a, b = printed.upper(), listed.upper()
    for name, rx in _QUALIFIERS:
        pa, pb = set(re.findall(rx, a)), set(re.findall(rx, b))
        if pa and pb and not (pa & pb):
            return name, "/".join(sorted(pa)), "/".join(sorted(pb))
    return None


def _named_sheets(v: _View, q: str, inv: dict) -> list[dict]:
    """Sheet numbers the question names ("is C-101 in the set", "what's on detail 3/S7.0"): in the set, listed in the
    drawing index, referenced by callouts the set prints."""
    from .inventory import sheet_key
    by_key = {}
    for e in _kind(v, "sheet"):
        if e["facts"].get("superseded_by"):
            continue
        for n in (e["facts"].get("number"), (e["facts"].get("number_from_index") or {}).get("number")):
            if n:
                by_key.setdefault(sheet_key(n), e)
    index = {sheet_key(x["number"]): x for x in ((inv.get("index") or {}).get("entries") or [])}
    out = []
    for m in _SHEET_REF.finditer(q.upper()):
        tok = m.group(1)
        if not re.search(r"[A-Z]", tok) or not re.search(r"\d", tok) or tok in ("L1", "L2", "L3", "B1"):
            continue
        k = sheet_key(tok)
        e, x = by_key.get(k), index.get(k)
        refs = [u for u in v.r.get("unresolved") or [] if u["kind"] == "callout_target_missing"
                and sheet_key((re.search(r"names sheet (\S+?),", str(u.get("why") or "")) or [None, ""])[1]) == k]
        if e is None and x is None and not refs:
            continue
        row = {"sheet": tok, "in_set": e is not None}
        if e is not None:
            nfi = e["facts"].get("number_from_index") or {}
            row.update({"sheet_id": e["key"], "title": resolved_of(e["facts"]).get("title") or e["facts"].get("title"),
                        "number_basis": "printed" if e["facts"].get("number") else nfi.get("basis")})
            row["contents"] = _sheet_contents(v, e["key"])
        if x is not None:
            row["drawing_index"] = {"listed": True, "title": x.get("title"), "listed_on": v.number.get(x.get("listed_on"), x.get("listed_on"))}
        elif (inv.get("index") or {}).get("entries_total"):
            row["drawing_index"] = {"listed": False}
        if refs:
            row["referenced_by"] = [u["why"] for u in refs][:4]
        if e is not None and x is not None:
            printed = " ".join([str(row.get("title") or ""), *((row.get("contents") or {}).get("views") or [])])
            diff = _qualifier_conflict(printed, str(x.get("title") or ""))
            if diff:
                # "S1.3A is it zone A or B": the drawing index says B, the sheet's own title says A — both said, the
                # sheet's title block governs what is drawn on it
                row["index_conflict"] = {
                    "qualifier": diff[0], "sheet_prints": diff[1], "index_lists": diff[2],
                    "say": f"{tok}: the sheet itself prints {diff[0]} {diff[1]} ({printed.strip()[:120]}), while the "
                           f"drawing index on {row['drawing_index']['listed_on']} lists it as {diff[0]} {diff[2]} "
                           f"(\"{x.get('title')}\"). The sheet's own title shows what is drawn on it; the index "
                           "differs (worth an RFI to correct the index)."}
        row["say"] = (f"{tok} is in the set" + (f" ({row.get('title')})" if row.get("title") else "")
                      + ("" if row.get("number_basis") in (None, "printed") else
                         f" [page {e['key'].partition('#')[2] or '1'}; its number was not read on the sheet: {row['number_basis']}]")
                      if e is not None else
                      f"{tok} is NOT in the uploaded set" + (" (the drawing index lists it" + (f" as {x.get('title')}" if x.get("title") else "")
                                                             + ")" if x is not None else "")
                      + ("; the set's callouts reference it" if refs else ""))
        out.append(row)
    return out[:12]


_SPEC_WORDS = re.compile(r"\bspec(?:ification)?s?\b|\bproject\s+manual\b", re.I)


_REVISION_ASK = re.compile(r"\brevis(?:ed|ions?|e)\b|\brevs?\b|\bre-?issued\b|\bchanged\s+since\b|\bupdated\s+since\b|"
                           r"\bdelta\b|\bclouded\b|\blatest\s+(?:issue|revision)\b", re.I)


def _sheet_revision(facts: dict) -> dict | None:
    """A sheet's latest revision past its issue, from its title-block issue rows: {rev, purpose, date}, or None when
    the sheet stands at its issue."""
    got = facts.get("revision")
    if isinstance(got, dict) and got.get("rev") is not None:
        return {k: got.get(k) for k in ("rev", "purpose", "date")}
    issue = facts.get("issue") if isinstance(facts.get("issue"), dict) else {}
    got = facts.get("issue_revision") or issue.get("latest_revision")
    if isinstance(got, dict) and (got.get("rev") is not None or got.get("purpose")):
        return {"rev": got.get("rev"), "purpose": got.get("purpose"), "date": got.get("date")}
    return None


def _revision_groups(rows: list[dict]) -> dict:
    """"Which sheets were revised": the sheets past their issue grouped by revision (number, purpose, date as each
    title block prints them), and the sheets still at their issue."""
    groups: dict = {}
    for r in rows:
        rv = r.get("revision")
        if rv:
            key = (str(rv.get("rev") or ""), str(rv.get("purpose") or ""), str(rv.get("date") or ""))
            groups.setdefault(key, []).append(r["sheet"])
    revised = [{"rev": k[0] or None, "purpose": k[1] or None, "date": k[2] or None, "sheets": v}
               for k, v in sorted(groups.items(), key=lambda kv: (kv[0][2], kv[0][0], kv[0][1]))]
    return {"revised": revised, "revised_count": sum(len(g["sheets"]) for g in revised),
            "at_issue": [r["sheet"] for r in rows if not r.get("revision")],
            "basis": "each sheet's title-block issue and revision rows; a revision differing in purpose or date is its own group"}


def _exact_sheet(q: str, sheets: list[dict]) -> dict | None:
    """The sheet a query names by its id: "plans.pdf#22" as the record keys it, or "plans#22" as the canvas header and
    the Assistant's page context write it (real-set check 2026-11-21: asked "atct-set.pdf#22", the foundation plan,
    sheet_facts answered page 12, an elevation, by title words, and the Assistant said the sheet had one note of nine)."""
    t = str(q or "").strip().strip("\"'`").lower()
    if not t or " " in t:
        return None
    keys = {str(e["key"]).lower(): e for e in sheets}
    for cand in (t, re.sub(r"^(.+?)(?<!\.pdf)#(\d+)$", r"\1.pdf#\2", t)):
        if cand in keys:
            return keys[cand]
    return None


def sheet_facts(project_id: str, query: str, *, project_dir: Path | None = None) -> dict:
    """Which sheets: by discipline (sheet number designator, title words, the drawing index), plan type ("is there a roof
    plan"), level and title words; a sheet number's presence in the set and in the drawing index; or the sheets a
    mark / schedule is on. A discipline or plan type with no sheet is said plainly, with what was searched and what the
    drawing index lists for it."""
    v = _View(_record(project_id, project_dir))
    from .inventory import plan_types_of
    inv = ((v.r.get("parts") or {}).get("plans") or {}).get("inventory") or {}
    q = " ".join(str(query or "").split())
    if _SPEC_WORDS.search(q):
        # "which sheets have the specs": the specification coverage (sheets that print sections, the sections each
        # prints, the manuals), never the sheet index
        from . import specs as _specs
        nums, codes, words = _specs._query_terms(q)
        if nums or codes or [w for w in words if w not in _specs._WHERE_STOP and w not in ("WHICH", "SHOWS", "SHOW")]:
            # "which sheet has the door hardware spec": that section's sheets
            got = _specs.spec_facts(project_id, q, project_dir=project_dir)
            if got.get("sections"):
                found = [{"what": f"{s['number']} {s.get('title') or ''}".strip(),
                          "sheets": s.get("sheets") or [s.get("source") or ""]} for s in got["sections"]]
                return {"status": "ok", "query": q, "disciplines": [], "levels": [], "count": 0, "sheets": [],
                        "found_on": found, "looked_in": ["specification sections (by number, title, product or code)"],
                        "sources": got.get("sources") or [], **_state(v)}
        got = _specs.where(v.r, q)
        found = [{"what": x["what"], **({"sheet": x["sheet"]} if x.get("sheet") else {"sheets": x.get("sheets") or []}),
                  **({"sheet_id": x["sheet_id"]} if x.get("sheet_id") else {})} for x in got["spec_locations"]]
        out = {"status": got["status"], "query": q, "disciplines": [], "levels": [], "count": 0, "sheets": [],
               "found_on": found, "specifications": got["coverage"], "all_sections": got["all_sections"],
               "say": got["say"], "looked_in": ["project manuals", "specification sections printed on drawing sheets",
                                                "sheets titled as specifications"], "sources": [], **_state(v)}
        if got["status"] == "not_in_record":
            out.update(searched=out["looked_in"], suggestions=[], next_read=None)
        return out
    sheets = [e for e in _kind(v, "sheet") if not e["facts"].get("superseded_by")]
    disc = [d for d, rx in _DISCIPLINES.items() if re.search(rx, q, re.I)]
    types = plan_types_of(q)
    if "floor plan" in types and len(types) > 1:
        types.remove("floor plan")       # "the second floor roof plan" asks for the roof plan
    levels = resolve.levels_named(q)

    def disciplines(e):
        return set(e["facts"].get("disciplines") or []) | {d for d in (e["facts"].get("discipline"),
                                                                       resolved_of(e["facts"]).get("discipline")) if d}
    hits = [e for e in sheets if (not disc or disciplines(e) & set(disc))
            and (not types or set(e["facts"].get("plan_types") or []) & set(types))
            and (not levels or set(e["facts"].get("levels") or []) & set(levels))]
    via = []
    found = []
    # "which sheet has the door schedule, and which has the panel schedules": each schedule phrase on its own
    for part in re.split(r",|;|\band\b|\bwhich\b", q, flags=re.I):
        if re.search(r"\bschedules?\b|\blegend\b", part, re.I):
            got, how = _schedules_for(v, part, sheets=True)      # "the schedules on A251A": that sheet's own
            if got and not how.startswith("sheet"):
                # every sheet that prints a schedule of that kind (a door schedule continued on a second sheet, an
                # enlarged plan's own schedule), the one with the most rows first
                kinds = {s["facts"].get("kind") for s in got} - {"reference_table", "non_schedule", "title_block", ""}
                got += [s for s in _kind(v, "schedule") if s["facts"].get("kind") in kinds and s not in got
                        and not (v.E.get(f"sheet:{s['facts'].get('sheet')}") or {}).get("facts", {}).get("superseded_by")]
                got.sort(key=lambda s: -len(s["facts"].get("row_ids") or []))
            found += [s for s in got if s not in found]
    if found:
        via = [{"what": s["facts"].get("title"), "sheet": s["facts"].get("sheet_number"), "sheet_id": s["facts"].get("sheet"),
                "rows": len(s["facts"].get("row_ids") or [])} for s in found[:12]]
        if not disc and not levels and all(re.search(r"schedules?$|legends?$", t) for t in types):
            types = []
            order = list(dict.fromkeys(s["facts"].get("sheet") for s in found))
            hits = sorted((e for e in sheets if e["key"] in order), key=lambda e: order.index(e["key"]))
    named = _named_sheets(v, q, inv)
    if not found and not named:
        for tok in re.findall(r"\b[A-Z]{1,5}-?\d{1,4}[A-Z]?\b", q.upper()):
            for e in _marks(v, tok)[:2]:
                via.append({"what": e["label"], "sheets": v.sheets(e["id"])[:12]})
    title_words = [w for w in re.findall(r"[A-Z]{3,}", q.upper()) if w not in (
        "THE", "WHICH", "WHAT", "SHEET", "SHEETS", "SHOW", "SHOWS", "WHERE", "LIST", "ARE", "THERE", "FLOOR", "PLAN",
        "PLANS", "DRAWINGS", "DRAWING", "FIRST", "SECOND", "THIRD", "LEVEL", "SET", "ALL", "AND", "FOR", "ANY", "HAS",
        "DOES", "INCLUDE", "INCLUDED", "HAVE", "THIS", "PROJECT", "ROOF", "SITE", "DETAIL", "DETAILS")
        and not any(re.search(rx, w, re.I) for rx in _DISCIPLINES.values())]
    if named:
        types = [t for t in types if t not in ("details", "schedules", "general notes")]
        hits = [e for e in hits if not disc or disciplines(e) & set(disc)] if (disc or types or levels) else []
    if named and not disc and not types and not levels:
        hits = []           # "is sheet C-101 in the set": the named sheet answers, not a list of every sheet
    if title_words and not via and not types and not named:
        titled = [e for e in hits if any(w in _sheet_titles(v, e["key"]) for w in title_words)]
        hits = titled or hits
    exact = _exact_sheet(q, sheets)
    if exact is not None:
        hits = [exact]      # the sheet asked for by its own id (the canvas' "plans.pdf#22"): that sheet, never a title match
    rows = [{"sheet": _sheet_entity_label(e), "sheet_id": e["key"],
             "title": resolved_of(e["facts"]).get("title") or e["facts"].get("title"),
             "views": (e["facts"].get("view_titles") or [])[:3],
             "discipline": resolved_of(e["facts"]).get("discipline") or e["facts"].get("discipline") or e["facts"].get("discipline_inferred"),
             "disciplines": sorted(disciplines(e)), "plan_types": e["facts"].get("plan_types") or [],
             "levels": e["facts"].get("levels") or [], "revision": _sheet_revision(e["facts"])}
            | ({"number_basis": (e["facts"].get("number_from_index") or {}).get("basis")} if not e["facts"].get("number")
               and e["facts"].get("number_from_index") else {})
            for e in (hits if found and not disc and not types and not levels else sorted(hits, key=lambda x: _sheet_entity_label(x)))]
    if exact is not None and rows:
        # one sheet asked for by id: what it prints, its notes in full (verbatim, with where), not only their count. With
        # the count alone the Assistant told a person the foundation plan's other 8 notes "were not captured"
        rows[0]["contents"] = _sheet_contents(v, exact["key"])
        rows[0]["notes"] = _sheet_notes(v, exact["key"])
    revisions = _revision_groups(rows) if _REVISION_ASK.search(q) else None
    idx = inv.get("index") or {}
    index_listed = {}
    for d in disc:
        listed = (idx.get("by_discipline") or {}).get(d) or []
        if listed:
            missing = [m["number"] for m in idx.get("missing_from_set") or [] if m.get("discipline") == d]
            index_listed[d] = {"listed": len(listed), "numbers": listed[:40], "not_in_set": missing[:40]}
    status = "ok" if rows or via or named else "not_in_record"
    searched = ["every current sheet's printed number (discipline designator), title, view titles and levels",
                "page text of pages whose sheet number was not read",
                "the drawing index printed on the sheets" + (f" ({idx.get('entries_total')} entries)" if idx.get("entries_total")
                                                            else " (none printed in the set)"),
                "schedules, codes and rooms by the sheets they are on"]
    out = {"status": status, "query": q, "disciplines": disc, "plan_types": types, "levels": levels, "count": len(rows),
           "sheets": rows[:80], "found_on": via, "named_sheets": named, "drawing_index_for_asked": index_listed,
           "inventory": {"by_discipline": {d: x["count"] for d, x in (inv.get("disciplines") or {}).items()},
                         "drawing_index": {"entries": idx.get("entries_total", 0), "listed_on": [v.number.get(s, s) for s in idx.get("listed_on") or []],
                                           "not_in_set": len(idx.get("missing_from_set") or [])},
                         "pages_without_readable_number": len([u for u in inv.get("unnumbered") or [] if not u.get("number_from_index")])},
           "looked_in": searched, "sources": [], **_state(v)}
    if revisions is not None:
        # "which sheets were revised": the revision groups lead (the sheet list after them is the set's inventory)
        out = {"status": out["status"], "query": q, "revisions": revisions, **{k: x for k, x in out.items()
                                                                              if k not in ("status", "query")}}
    notes = [f"the drawing index lists {x['listed']} {d.replace('_', ' ')} sheet(s); {len(x['not_in_set'])} of them are not in "
             f"the uploaded set ({', '.join(x['not_in_set'][:10])})" for d, x in index_listed.items() if x["not_in_set"]]
    if notes:
        out["index_note"] = "; ".join(notes) + "."
    if status == "not_in_record" or ((disc or types) and not rows):
        what = " / ".join([d.replace("_", " ") + " sheets" for d in disc] + types) or "that sheet"
        listed_note = "; ".join(f"the drawing index lists {x['listed']} {d.replace('_', ' ')} sheet(s)"
                                + (f", {len(x['not_in_set'])} of them not uploaded ({', '.join(x['not_in_set'][:8])})" if x["not_in_set"] else "")
                                for d, x in index_listed.items())
        out["status"] = "not_in_record" if not via and not named else "partial"
        out["say"] = (f"{what[0].upper() + what[1:]}: not found in the indexed record (searched: sheet numbers, titles, view "
                      f"titles, page text{', the drawing index' if idx.get('entries_total') else ''}). "
                      + (listed_note[0].upper() + listed_note[1:] + "." if listed_note else "")
                      + (f" {out['inventory']['pages_without_readable_number']} page(s) have no readable sheet number."
                         if out["inventory"]["pages_without_readable_number"] else ""))
        out["searched"] = searched
        out["missing"] = [out["say"]]
    return out


# ── project facts and specifications (Tracks B and C), with the record's own fallback ──

_FACT_TOPICS = {
    "occupancy": r"OCCUPAN|USE GROUP|OCCUPANT LOAD|EGRESS|LIFE SAFETY",
    "code": r"\bCODE\b|\bIBC\b|\bNFPA\b|\bASCE\b|\bIRC\b|\bADA\b|BUILDING CODE",
    "construction_type": r"CONSTRUCTION TYPE|TYPE OF CONSTRUCTION|\bV-?B\b|\bII-?B\b|FIRE RESISTANCE",
    "loads": r"LIVE LOAD|DEAD LOAD|\bPSF\b|WIND|SNOW|SEISMIC|DESIGN LOAD|\bLOADS?\b|JOIST|RAFTER|FRAMING|STUDS?\b|SHEATHING|SUBFLOOR",
    "framing": r"JOIST|STUD|RAFTER|FRAMING|SHEATHING|BEAM|HEADER|LUMBER",
    "structural": r"SOIL|BEARING|CONCRETE|F'C|\bPSI\b|STEEL|REBAR|REINFORC|SLAB|FOUNDATION|FOOTING|DECK",
    "utilities": r"\bSERVICE\b|UTILITY|METER|TRANSFORMER|\bMAIN\b",
    "sprinkler": r"SPRINKLER|DENSITY|GPM|HAZARD|NFPA 13|HOSE",
    "area": r"BUILDING AREA|GROSS|\bSF\b|SQUARE FEET|AREA OF WORK|RENOVATION",
    "scope": r"SCOPE|NOT IN CONTRACT|NOT PART OF|ALTERNATE|BY OTHERS|N\.?I\.?C",
    "issue": r"ISSUE|REVISION|RELEASED|NOT FOR CONSTRUCTION|PERMIT|BID SET|ADDENDUM|CONSTRUCTION DOCUMENTS|\bCD\b",
    "people": r"ARCHITECT|ENGINEER|OWNER|CONSULTANT|CONTRACTOR",
}


_TOPIC_DISCIPLINES = {"loads": ("structural",), "structural": ("structural",), "framing": ("structural",),
                      "sprinkler": ("fire_protection",), "occupancy": ("general", "architectural"),
                      "code": ("general", "architectural"), "construction_type": ("general", "architectural"),
                      "area": ("general", "architectural"), "utilities": ("electrical",)}
_NOTES_SHEET = re.compile(r"NOTES|GENERAL|CRITERIA|CODE|LIFE SAFETY|LEGEND|COVER|ABBREVIATION|SCHEDULES?", re.I)


def _facts_fallback(v: _View, topic: str, query: str) -> dict:
    """The record's own reference tables and general notes on a fact topic, the topic's discipline first (loads from
    the structural sheets, a sprinkler density from fire protection), and the pages to read them on."""
    rx = re.compile(_FACT_TOPICS.get(topic) or "|".join(re.escape(w) for w in re.findall(r"[A-Z]{4,}", str(query).upper())) or "^$")
    prefer = _TOPIC_DISCIPLINES.get(topic, ())

    def disc(sid):
        f = (v.E.get(f"sheet:{sid}") or {}).get("facts") or {}
        return f.get("discipline") or (resolved_of(f).get("discipline") if f else None)

    def rank(item):
        sid = (item.get("source") or {}).get("sheet_id") or ""
        return (0 if not prefer or disc(sid) in prefer else 1, 0 if item.get("by_title") else 1)
    tables, notes = [], []
    for s in _kind(v, "schedule"):
        title = str(s["facts"].get("title") or "")
        rows = [v.E[r] for r in s["facts"].get("row_ids") or [] if r in v.E]
        text_rows = [r for r in rows if rx.search(" ".join(str(x) for x in (r["facts"].get("cells") or {}).values()).upper())]
        if rx.search(title.upper()) or text_rows:
            tables.append({"table": title, "sheet": s["facts"].get("sheet_number"), "by_title": bool(rx.search(title.upper())),
                           "rows": [{k: val for k, val in (r["facts"].get("cells") or {}).items() if str(val).strip()}
                                    for r in (rows if rx.search(title.upper()) else text_rows)[:15]],
                           "source": v.src((s.get("sources") or [None])[0])})
    for n in _kind(v, "note"):
        text = str(n["facts"].get("text") or "")
        if rx.search(text.upper()) or rx.search(str(n["facts"].get("heading") or "").upper()):
            notes.append({"note": n["label"], "heading": n["facts"].get("heading"), "text": " ".join(text.split()),
                          "number": n["facts"].get("key") or "", "sheet": v.number.get((n.get("sheet_ids") or [""])[0], ""),
                          "quote_verbatim": True, "source": v.src((n.get("sources") or [None])[0])})
    tables.sort(key=rank)
    notes.sort(key=rank)
    pages = []
    for t in [x for x in tables[:3] + notes[:3] if rank(x)[0] == 0] or tables[:2] + notes[:2]:
        src = t.get("source") or {}
        if src.get("sheet_id") and not any(p["sheet_id"] == src["sheet_id"] for p in pages):
            pages.append(page(v, src["sheet_id"], [src.get("bbox_norm")], f"{t.get('table') or t.get('heading') or t.get('note')}",
                              pad=0.08, min_w=0.3, min_h=0.25))
    if prefer and not any(disc(p["sheet_id"]) in prefer for p in pages):
        # nothing indexed on the topic in its discipline: that discipline's notes / general sheets, whole
        sheets = sorted((e for e in _kind(v, "sheet") if e["facts"].get("discipline") in prefer
                         and not e["facts"].get("superseded_by")),
                        key=lambda e: (0 if _NOTES_SHEET.search(_sheet_titles(v, e["key"])) else 1, e["facts"].get("number") or "~"))
        pages = [{**page(v, e["key"], [], f"the {e['facts'].get('discipline', '').replace('_', ' ')} sheet {e['facts'].get('number')} "
                           f"({' '.join(_sheet_titles(v, e['key']).split()[:6]).lower()}): the record indexed no table or note on this"),
                  **({"q": _TOPIC_Q[topic]} if _TOPIC_Q.get(topic) else {})}
                 for e in sheets[:2]] + pages
    return {"tables": tables[:8], "notes": notes[:12], "pages": pages}


# a whole sheet is read through the word its topic is printed with (its lines and their neighbours), not 800 lines of it
_TOPIC_Q = {"loads": "LOAD", "sprinkler": "GPM", "occupancy": "OCCUPAN", "code": "CODE", "construction_type": "CONSTRUCTION",
            "utilities": "SERVICE", "structural": "PSI"}


SIBLINGS_MAX = 16
_SERVICE_Q = re.compile(r"\belectrical\s+service\b|\bservice\s+(?:size|entrance|rating|amps?|voltage)\b|\bexisting\s+service\b|"
                        r"\butility\s+transformer\b|\btransformers?\b|\bmain\s+(?:distribution|switchboard|breaker|panel)\b|"
                        r"\bdistribution\s+panel\b|\bswitchboard\b|\bexisting\s+panels?\b|\bpanelboards?\b|\bone[\s-]*line\b|"
                        r"\briser\s+diagram\b", re.I)


def _fact_key(f: dict) -> tuple:
    return (f.get("sheet_id"), tuple(f.get("bbox_norm") or ()), str(f.get("value")))


def fact_siblings(v: _View, facts: list) -> list[dict]:
    """The other rows of the block or table an answered fact sits in (wind speed's block prints the roof live load;
    an occupant load row's table prints the egress widths, stairs and exits): the record's printed facts on the same
    sheet under the same criteria heading, or printed in the same column right above / below the answered ones, capped.
    So an answer that reads one row of a code table carries the table."""
    block = ((v.r.get("parts") or {}).get("plans") or {}).get("facts") or {}
    every = [f for f in block.get("facts") or [] if isinstance(f, dict) and f.get("topic") != "alternate"]
    asked = [f for f in facts or [] if isinstance(f, dict) and f.get("sheet_id")]
    if not asked or not every:
        return []
    have = {_fact_key(f) for f in asked}
    heads = {(f.get("sheet_id"), f.get("criteria_heading")) for f in asked if f.get("criteria_heading")}
    boxes = [(f["sheet_id"], f["bbox_norm"]) for f in asked if f.get("bbox_norm")]
    out = []
    for f in every:
        if _fact_key(f) in have or not f.get("sheet_id"):
            continue
        same_head = (f.get("sheet_id"), f.get("criteria_heading")) in heads and f.get("criteria_heading")
        b = f.get("bbox_norm")
        near = b and any(sid == f["sheet_id"] and abs(b[0] - a[0]) < 0.02 and -0.06 < b[1] - a[1] < 0.06
                         for sid, a in boxes)
        if same_head or near:
            have.add(_fact_key(f))
            out.append({k: f.get(k) for k in ("topic", "value", "unit", "qualifier", "sheet_no", "sheet_id", "bbox_norm",
                                               "quote", "criteria_heading") if f.get(k) not in (None, "")})
    out.sort(key=lambda f: (f.get("sheet_no") or "", (f.get("bbox_norm") or [0, 0])[0], (f.get("bbox_norm") or [0, 0])[1]))
    return out[:SIBLINGS_MAX]


def electrical_service(v: _View) -> dict:
    """The electrical service as the drawings print it: every panelboard / switchboard with its header (voltage,
    phases, wires, bus and main ratings, fed from) and whether it is marked EXISTING, new and existing both listed; the
    one-line / riser diagram text about the service (utility transformer, service size, meters); the feeder
    schedules. Each with its sheet."""
    panels = []
    for s in _kind(v, "schedule"):
        f = s["facts"]
        if f.get("kind") != "panel":
            continue
        h = f.get("panel_header") or {}
        panels.append({"panel": h.get("name") or re.split(r"[:#]", str(f.get("title") or ""))[-1].strip() or f.get("title"),
                       "title": f.get("title"), "sheet": f.get("sheet_number") or v.number.get(f.get("sheet") or "", ""),
                       "existing": bool(h.get("existing")), "header": {k: val for k, val in h.items() if k not in ("name", "existing")},
                       "circuit_rows": len(f.get("row_ids") or []), "read_by": f.get("read_by") or "",
                       "source": v.src((s.get("sources") or [None])[0], text=False)})
    panels.sort(key=lambda p: (not re.search(r"\b(?:DP|MDP|MSB|SWBD|DISTRIB|SWITCHBOARD)", str(p["title"]), re.I),
                               p["sheet"], str(p["panel"])))
    lines = []
    for e in _kind(v, "sheet"):
        for ln in e["facts"].get("service_lines") or []:
            lines.append({**ln, "sheet": v.number.get(e["key"], e["key"]), "sheet_id": e["key"]})
    feeders = [{"schedule": s["facts"].get("title"), "sheet": s["facts"].get("sheet_number"), "rows": len(s["facts"].get("row_ids") or [])}
               for s in _kind(v, "schedule") if s["facts"].get("kind") == "conductor"]
    out = {}
    if panels:
        out["panels"] = panels[:24]
    if lines:
        out["one_line"] = lines[:40]
    if feeders:
        out["feeder_schedules"] = feeders[:4]
    return out


def project_facts(project_id: str, topic: str, query: str = "", *, project_dir: Path | None = None) -> dict:
    """Project facts (code, occupancy, loads, scope, areas, issue status): Track B's composite
    (project_record.facts.project_facts) when it is installed, else the record's tables and notes on the topic; with
    the sibling rows of the blocks its facts sit in, and the electrical service block for a service question."""
    out = _project_facts(project_id, topic, query, project_dir=project_dir)
    try:
        v = _View(_record(project_id, project_dir))
    except Exception:   # noqa: BLE001
        return out
    if out.get("facts") and out.get("status") in ("ok", "partial"):
        sib = fact_siblings(v, out["facts"])
        if sib:
            out["siblings"] = sib
    if topic == "utilities" or _SERVICE_Q.search(str(query or "")):
        svc = electrical_service(v)
        if svc:
            out["electrical_service"] = svc
            out["sources"] = (list(out.get("sources") or []) + [p["source"] for p in svc.get("panels") or [] if p.get("source")])[:MAX_ITEMS]
            if out.get("status") in ("not_in_record", "partial"):
                existing = [p["panel"] for p in svc.get("panels") or [] if p["existing"]]
                out.update(status="ok", do_not_guess=False,
                           say=(f"{len(svc.get('panels') or [])} panel(s) printed with their headers"
                                + (f" ({len(existing)} marked existing: {', '.join(existing)})" if existing else "")
                                + (f"; {len(svc.get('one_line') or [])} line(s) of one-line / riser diagram text" if svc.get("one_line") else "")
                                + "."))
                out.pop("missing", None)
    return out


def _project_facts(project_id: str, topic: str, query: str = "", *, project_dir: Path | None = None) -> dict:
    try:
        from project_record import facts as _facts
        fn = getattr(_facts, "project_facts", None)
    except ImportError:
        fn = None
    composite_miss = None
    if fn is not None:
        try:
            # the person's own words first: the composite matches its topics, synonyms and qualifiers ("occupant load
            # second floor") from them; the classifier's topic name only when there are no words
            got = fn(project_id, query or topic, **({"project_dir": project_dir} if project_dir else {}))
            if isinstance(got, dict) and got.get("status") in ("ok", "partial"):
                return {**got, "composite": "project_facts"}
            composite_miss = got if isinstance(got, dict) and got.get("status") == "not_in_record" else None
        except Exception:   # noqa: BLE001 - the record's own fallback answers instead
            import logging
            logging.getLogger("spline").warning("project_facts failed for %s; the record's fallback answers", project_id,
                                                exc_info=True)
    v = _View(_record(project_id, project_dir))
    fb = _facts_fallback(v, topic, query)
    cov = [f"reference tables and general notes in the record matching {topic or 'the question'}"]
    status = "partial" if fb["tables"] or fb["notes"] else "not_in_record"
    out = {"status": status, "query": query or topic, "topic": topic, "tables": fb["tables"], "notes": fb["notes"],
           "composite": "record_fallback", "looked_in": cov, "conflicts": [],
           "missing": ["no project-facts composite: the matching tables and notes are listed; confirm on the pages"],
           "sources": [t["source"] for t in fb["tables"] + fb["notes"] if t.get("source")][:MAX_ITEMS], **_state(v)}
    if status == "not_in_record":
        out.update({k: val for k, val in _not_in_record("Project fact", query or topic, cov).items() if k not in ("status",)})
    if composite_miss:
        # the facts composite read every sheet for it and found nothing: said plainly, with what it searched, so the
        # answer never fills the gap
        out["facts_composite"] = {k: composite_miss.get(k) for k in ("say", "searched", "topics", "sheets_to_read") if composite_miss.get(k)}
        out["say"] = composite_miss.get("say") or out.get("say")
        out["searched"] = (composite_miss.get("searched") or []) + cov
        out["do_not_guess"] = True
        if status == "partial":
            out["missing"] = [composite_miss.get("say") or "no printed fact matches",
                              "the matching tables and notes are listed; confirm on the pages"]
    return _with_relevant(out, fb["pages"])


SPEC_RESULT_CHARS = 14500      # under the tool's 16000 result limit, so the generic sampler never cuts a quote


def fit_spec_result(res: dict, limit: int = SPEC_RESULT_CHARS) -> dict:
    """spec_facts under the tool result limit, cut deterministically from the least relevant end: each section's
    clauses are ranked by relevance (the composite's order), so the tail clauses go first (each section keeps its two
    best), then the related lists, then the outline. What was cut is said (clauses_omitted), never silently lost."""
    import json as _json

    def size():
        return len(_json.dumps(res, separators=(",", ":"), default=str))
    sections = [s for s in res.get("sections") or [] if isinstance(s, dict)]
    while size() > limit:
        longest = max((s for s in sections if len(s.get("clauses") or []) > 2), default=None,
                      key=lambda s: len(s.get("clauses") or []))
        if longest is None:
            break
        longest["clauses"] = longest["clauses"][:-1]
        longest["clauses_omitted"] = longest.get("clauses_omitted", 0) + 1
    for key in ("related", "parts", "references_sections"):
        for s in sections:
            if size() <= limit:
                return res
            if s.get(key):
                s[key] = {} if isinstance(s[key], dict) else []
                s.setdefault("omitted", []).append(key)
    return res


def spec_facts(project_id: str, query: str, *, project_dir: Path | None = None) -> dict:
    """Specification sections for a question: Track C's composite (project_record.specs.spec_facts) when installed,
    else the record's spec sections matching the words or number, and the sheets titled SPECIFICATIONS when the
    project manual is bound into the drawings."""
    try:
        from project_record import specs as _specs
        fn = getattr(_specs, "spec_facts", None)
    except ImportError:
        fn = None
    if fn is not None:
        try:
            got = fn(project_id, query, **({"project_dir": project_dir} if project_dir else {}))
            if isinstance(got, dict) and got.get("status"):
                return fit_spec_result({**got, "composite": "spec_facts"})
        except Exception:   # noqa: BLE001
            import logging
            logging.getLogger("spline").warning("spec_facts failed for %s; the record's fallback answers", project_id,
                                                exc_info=True)
    v = _View(_record(project_id, project_dir))
    specs = _kind(v, "spec")
    words = [w for w in re.findall(r"[A-Z]{4,}", str(query).upper()) if w not in ("SPEC", "SPECS", "SECTION", "WHAT",
                                                                                  "DOES", "SAY", "ABOUT", "THERE", "PROJECT", "MANUAL")]
    num = re.search(r"\b(\d{2})\s?(\d{2})\s?(\d{2})\b", str(query))
    hits = [s for s in specs if (num and canonical(s["facts"].get("number")) == "".join(num.groups()))
            or any(w in str(s["facts"].get("title") or "").upper() for w in words)]
    spec_sheets = [e for e in _kind(v, "sheet") if re.search(r"SPECIFICATION|PROJECT MANUAL", _sheet_titles(v, e["key"]))]
    cov = [f"specification sections in the record ({len(specs)} indexed)", "sheets titled SPECIFICATIONS in the drawings"]
    out = {"query": query, "sections": [{"section": s["facts"].get("number"), "title": s["facts"].get("title"),
                                         "products": [p["text"][:200] for p in s["facts"].get("products") or []][:4],
                                         "source": v.src((s.get("sources") or [None])[0])} for s in hits[:12]],
           "sections_indexed": len(specs), "all_sections": sorted(f"{s['facts'].get('number')} {s['facts'].get('title') or ''}".strip()
                                                                  for s in specs)[:60],
           "spec_sheets": [e["facts"].get("number") for e in spec_sheets], "composite": "record_fallback",
           "looked_in": cov, "conflicts": [], "sources": [], **_state(v)}
    out["status"] = "ok" if hits else ("partial" if specs or spec_sheets else "not_in_record")
    if not hits:
        out["missing"] = ["no indexed specification section matches" + (
            "; the drawings carry specification sheets: read them" if spec_sheets else "")]
    return _with_relevant(out, [page(v, e["key"], [], "a specification sheet bound into the drawings") for e in spec_sheets[:3]])


# ── status, review, the record's own views ──────────────────────────────────

def summary(project_dir: Path) -> dict | None:
    """The compact record summary the project context block carries: counts, open review items and coverage failures.
    Read from the stored record only (no rebuild): small and stable between turns."""
    record = storage.load(Path(project_dir))
    if not record:
        return None
    E = record.get("entities") or {}
    counts = defaultdict(int)
    for e in E.values():
        counts[e["kind"]] += 1
    parts = record.get("parts") or {}
    failed = []
    for name in storage.PARTS:
        for src, state in ((parts.get(name) or {}).get("status") or {}).items():
            if not str(state).startswith(("read", "none")):
                failed.append(f"{src}: {state}")
    failed += [f"{k}: {v}" for k, v in (record.get("failures") or {}).items()]
    return {"state": record.get("state"), "counts": dict(counts),
            "open_conflicts": sum(1 for c in record.get("conflicts") or [] if c.get("status") == "open"),
            "unresolved": len(record.get("unresolved") or []), "coverage_failures": failed[:6]}


def summary_text(project_dir: Path) -> str:
    s = summary(project_dir)
    if not s:
        return ""
    c = s["counts"]
    kinds = ", ".join(f"{c[k]} {k.replace('_', ' ')}s" for k in ("sheet", "room", "code", "schedule", "opening",
                                                                 "hardware_set", "spec", "condition") if c.get(k))
    line = (f"# PROJECT RECORD ({s['state']}): {kinds}. Open review items: {s['open_conflicts']} conflict(s), "
            f"{s['unresolved']} unresolved.")
    if s["coverage_failures"]:
        line += " Not read: " + "; ".join(s["coverage_failures"]) + "."
    return line


def project_review(project_id: str, *, project_dir: Path | None = None, limit: int = 40) -> dict:
    got = api.review(project_id, project_dir=project_dir, limit=limit)
    v = _View(_record(project_id, project_dir))
    return {"status": "ok", "counts": got["counts"], "truncated": got["truncated"],
            "conflicts": [{"about": c["label"], "field": c["field"],
                           "values": [{"value": x.get("value"), "source": v.src(x.get("source"))} for x in c["values"]][:4]}
                          for c in got["conflicts"]],
            "unresolved": [{"kind": u["kind"], "about": u["label"], "why": u["why"],
                            "suggested_action": u.get("suggested_action") or "",
                            **({"sources": [s for s in (v.src(x) for x in u["sources"]) if s][:4]} if u.get("sources") else {})}
                           for u in got["unresolved"]],
            "corrections_awaiting_confirmation": [{"about": r["label"], "field": r["field"], "proposed": r["value"]}
                                                  for r in proposals.pending(project_id, project_dir=project_dir)][:20],
            "sources": [], **_state(v)}


def project_status(project_id: str, readiness: dict | None, *, project_dir: Path | None = None) -> dict:
    s = summary(_dir(project_id, project_dir)) or {}
    review = api.review(project_id, project_dir=project_dir, limit=12)
    checks = [{"label": c.get("label"), "status": c.get("status"), "detail": c.get("detail")}
              for c in (readiness or {}).get("checks") or []]
    open_items = [{"kind": u["kind"], "about": u["label"], "why": u["why"]} for u in review["unresolved"][:12]]
    left = [c for c in checks if c["status"] in ("block", "warn")]
    return {"status": "ok" if readiness is not None else "partial",
            "readiness": {"level": (readiness or {}).get("level"), "checks": checks, "left_to_do": left},
            "record": {"state": s.get("state"), "counts": s.get("counts"), "review_counts": review["counts"],
                       "top_open_items": open_items, "coverage_failures": s.get("coverage_failures") or []},
            "sources": [], **({"missing": ["the readiness check could not run"]} if readiness is None else {})}


def get_record(project_id: str, query: str, *, project_dir: Path | None = None) -> dict:
    """An entity by id ("code:CPT-2", "room:A206") or by text (its key or label): the entity, its links one hop with
    their targets and sources, its conflicts and unresolved items."""
    q = str(query or "").strip()
    target = q if ":" in q else None
    if target is None:
        hits = api.search(project_id, q, limit=6, project_dir=project_dir)
        exact = [h for h in hits["results"] if canonical(h["id"].partition(":")[2].split("@")[0].rsplit(":", 1)[-1]) == canonical(q)]
        named = [h for h in exact if h["kind"] in ("code", "opening", "room", "hardware_set", "spec", "sheet")]
        exact = named if len(named) == 1 else exact     # "CPT-1" is the code, not its schedule row
        if len(exact) == 1 or (hits["results"] and len(hits["results"]) == 1):
            target = (exact or hits["results"])[0]["id"]
        elif not hits["results"]:
            v = _View(_record(project_id, project_dir))
            return {**_not_in_record("Nothing named", q, ["every record entity's key, label and aliases"]), **_state(v)}
        else:
            return {"status": "partial", "query": q, "ambiguous": True, "candidates": hits["results"],
                    "missing": ["several record entities match; pick one by id"], "sources": []}
    got = api.get(project_id, target, project_dir=project_dir, link_limit=60)
    if not got.get("found"):
        return {**_not_in_record("Nothing with id", q, ["record entity ids"], [s["label"] for s in got.get("suggestions") or []])}
    record = _record(project_id, project_dir)
    v = _View(record)
    e = got["entity"]
    links = defaultdict(list)
    for lk in got["links"]:
        links[f"{lk['rel']} ({lk['direction']})"].append({"to": lk["other"]["label"], "id": lk["other"]["id"],
                                                         "kind": lk["other"]["kind"], "how": _method_word(lk),
                                                         "confidence": lk["confidence"], "source": v.src(lk.get("source"))})
    return {"status": "ok" if e["status"] == "ok" else "partial", "entity": {"id": e["id"], "kind": e["kind"],
            "label": e["label"], "status": e["status"], "facts": api._brief(e["facts"], 24)},
            "links": {k: rows[:MAX_ITEMS] for k, rows in links.items()}, "links_total": got["links_total"],
            "conflicts": v.conflicts(e["id"]), "unresolved": v.unresolved(e["id"]),
            "sources": [v.src(s) for s in e["sources"][:8]], **_state(v)}


def search_record(project_id: str, text: str, kinds=None, *, project_dir: Path | None = None, limit: int = 20) -> dict:
    got = api.search(project_id, text, kinds=kinds, limit=limit, project_dir=project_dir)
    if not got["results"]:
        return _not_in_record("Nothing matching", str(text), [f"record entities{' of kinds ' + ', '.join(kinds) if kinds else ''}"])
    return {"status": "ok", "query": text, "results": got["results"], "total": got["total"], "sources": []}


# ── conditions: a code's definition, for the build-up ───────────────────────

def condition_definition(project_dir: Path, tag: str) -> dict | None:
    """What the record says defines a finish code, for doc_conditions (build-up from the documents): its schedule row
    cells (with the row's source), its legend description, the specification sections and products. None when the
    record does not hold the code (the caller falls back to the paid-parse model)."""
    record = storage.load(Path(project_dir))
    if not record:
        return None      # a project the index never linked: the old path answers (nothing is built from here)
    # A code is defined by the plans and the specifications; a canvas edit (the takeoff's own new condition or shape)
    # does not change it. Rebuilding on one inside each condition a floor takeoff adds waited on the whole record every
    # time (live 2026-10-29, Office Building A161A: 16-45 s of a takeoff in storage.ensure); the background refresh catches up.
    if {"plans", "specs"} & set(storage.stale_parts(record, storage.current_key(Path(project_dir)))):
        record = storage.ensure(Path(project_dir))
    if not record or record.get("state") != "ready":
        return None
    v = _View(record)
    key = canonical(str(tag or "").split(" — ")[0])
    cands = [e for k, e in v.E.items() if e["kind"] == "code" and canonical(e["key"].split("@")[0]) == key]
    finish = [e for e in cands if e["facts"].get("family") not in ("electrical", "plumbing", "mechanical", "hvac_air")]
    if not cands:
        return None
    e = (finish or cands)[0]
    rows = [lk["to"] for lk in v.outs(e["id"], "defined_by", "row") if lk["method"] != "near_key"]
    legends = [lk["to"] for lk in v.outs(e["id"], "defined_by", "legend") if lk["method"] != "near_key"]
    if not rows and not legends:
        return None
    row = v.E[rows[0]] if rows else None
    out = {"code": e["label"], "family": e["facts"].get("family"), "entity_id": e["id"]}
    if row is not None:
        rf = row["facts"]
        sched = v.E.get(rf.get("schedule") or "") or {}
        out["row"] = {"cells": dict(rf.get("cells") or {}), "schedule_title": rf.get("table_title") or "",
                      "sheet_id": rf.get("sheet"), "sheet_number": v.number.get(rf.get("sheet") or "", ""),
                      "bbox_norm": (row.get("sources") or [{}])[0].get("bbox_norm"),
                      "schedule_kind": (sched.get("facts") or {}).get("kind"), "excluded": bool(rf.get("excluded"))}
    if legends:
        lg = v.E[legends[0]]
        out["legend"] = {"description": lg["facts"].get("description") or "", "title": lg["facts"].get("legend_title") or "",
                         "sheet_id": (lg.get("sheet_ids") or [""])[0], "sheet_number": v.number.get((lg.get("sheet_ids") or [""])[0], ""),
                         "bbox_norm": (lg.get("sources") or [{}])[0].get("bbox_norm")}
    out["specs"] = [{"number": v.E[lk["to"]]["facts"].get("number"), "title": v.E[lk["to"]]["facts"].get("title"),
                     "products": [p["text"] for p in v.E[lk["to"]]["facts"].get("products") or []
                                  if not p.get("codes") or e["key"].split("@")[0] in p["codes"]][:4]}
                    for lk in v.outs(e["id"], "specified_in", "spec")]
    return out
