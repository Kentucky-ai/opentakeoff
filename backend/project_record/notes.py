"""Notes as printed: a keynote, general note, sheet note or schedule note found by its number, sheet and heading, and
returned word for word (2026-10-28).

A note is the contract's own words: an answer that paraphrases it drops clauses ("... UNLESS NOTED OTHERWISE", "...
AT NO ADDITIONAL COST"). note_facts finds the note in the record (note entities: keynote rows and note paragraphs, with
their number, heading and sheet) and returns its full text marked `quote_verbatim`, so the reply quotes it in code and
a hand-off tells the model to quote, never paraphrase.

    note_facts(project_id, "what does keynote 3 on A-101 say")
        → {status ok, notes: [{note, number, sheet, heading, kind, text, quote_verbatim}], quote_verbatim}
"""
from __future__ import annotations

import re
from pathlib import Path

from .schema import canonical

# "keynote 3", "key note #12", "general note 4", "sheet note B", "note 2 of the door schedule", "demolition note 5"
NOTE_NUMBER = re.compile(r"\b(?P<kind>key(?:ed)?\s*-?\s*notes?|general\s+notes?|sheet\s+notes?|plan\s+notes?|"
                         r"(?:[a-z]+\s+)?notes?)(?:\s+(?:no\.?|number)?\s*|\s*#\s*)(?P<n>\d{1,3}[A-Z]?|(?-i:[A-Z]{1,2})-?\d{1,3}[A-Z]?|(?-i:[A-Z]))\b"
                         r"(?!\s*[-./]?\d)",
                         re.I)
# "what does ... note ... say", "read me the partition notes", "the wording of general note 3"
NOTE_ASK = re.compile(r"\b(?:what\s+(?:does|do|did)|read(?:\s+me)?|quote|text\s+of|wording\s+of|exact\s+(?:words?|text))\b"
                      r".{0,60}\b(?:key\s*-?\s*)?notes?\b|\bnotes?\b.{0,80}\b(?:say|says|said|state|states|read|reads|"
                      r"require|requires|mean|means)\b", re.I)
_STOP = {"WHAT", "DOES", "THE", "SAY", "SAYS", "NOTE", "NOTES", "KEYNOTE", "KEYNOTES", "KEY", "SHEET", "ON", "OF", "FOR",
         "READ", "ME", "QUOTE", "TEXT", "WORDING", "EXACT", "PLEASE", "STATE", "STATES", "REQUIRE", "REQUIRES", "IS", "ARE",
         "THIS", "THAT", "AND", "WITH", "ABOUT", "NUMBER", "NO", "TELL", "WHICH", "MEAN", "MEANS", "PLAN", "DRAWING",
         "GENERAL", "DO", "DID", "WORDS", "HOW", "IT", "IN"}
MAX_NOTES = 24
_COVERAGE = ["keynote legends and keynote schedules", "general / sheet notes paragraphs on every sheet (with their headings)",
             "notes printed under schedules"]


def _clean(text: str) -> str:
    return " ".join(str(text or "").split())


def ask(text: str) -> dict | None:
    """{number, kind_words} when a question asks what a note says (numbered, or a heading's notes), else None."""
    t = " ".join(str(text or "").split())
    m = NOTE_NUMBER.search(t)
    if m and (NOTE_ASK.search(t) or re.match(r"^\s*(?:what(?:'s| is)|read|quote|show|give)\b", t, re.I)):
        return {"number": m.group("n").upper(), "kind": m.group("kind")}
    if NOTE_ASK.search(t):
        return {"number": "", "kind": ""}
    return None


def note_facts(project_id: str, query: str, *, project_dir: Path | None = None) -> dict:
    """The note(s) a question names, word for word with sheet, number and heading (see the module doc)."""
    from . import answers
    v = answers._View(answers._record(project_id, project_dir))
    q = " ".join(str(query or "").split())
    a = ask(q) or {"number": "", "kind": ""}
    number = canonical(a["number"])
    keynote = bool(re.search(r"\bkey(?:ed)?\s*-?\s*notes?\b", q, re.I))
    named = answers.sheets_named(v, q) or [row["sheet_id"] for row in answers._named_sheets(v, q, {})
                                           if row.get("in_set") and row.get("sheet_id")]
    sheet_words = {canonical(v.number.get(s, s)) for s in named}
    if number and number in {canonical(n) for n in v.number.values() if n}:
        number = ""         # "the notes on A101": a sheet of the set, not a note's number
    words = [w for w in re.findall(r"[A-Z]{3,}", q.upper()) if w not in _STOP and canonical(w) not in sheet_words]
    if keynote:
        # the keynotes of a view the question names ("the second floor ceiling plan"): that view's sheet, and the
        # view's own title words are no note words (the view filter below keeps the keynotes drawn in it)
        asked = answers.views_named(v, q, named or None)
        if asked:
            named = named or list(dict.fromkeys(x["sheet_id"] for x in asked))
            titled = set().union(*(answers._title_stems(x["title"]) for x in asked))
            words = [w for w in words if not answers._has(w[:5], titled) and w not in answers._LEVEL_NAMES]
    notes = [e for e in answers._kind(v, "note")]

    def sheet_of(e):
        return (e.get("sheet_ids") or [""])[0]

    def score(e):
        f = e["facts"]
        head = str(f.get("heading") or "").upper()
        sc = sum(2 for w in words if w[:5] in head) + sum(1 for w in words if w[:5] in str(f.get("text") or "").upper()[:200])
        if keynote and (f.get("kind") == "keynote" or "KEY" in head):
            sc += 3
        if re.search(r"\bgeneral\s+notes?\b", q, re.I) and "GENERAL" in head:
            sc += 3
        return sc
    cands = [e for e in notes if not number or canonical(e["facts"].get("key")) == number]
    elsewhere = []
    if named:
        on = [e for e in cands if sheet_of(e) in named]
        elsewhere = [e for e in cands if sheet_of(e) not in named]
        cands = on
    if not number:
        cands = [e for e in cands if score(e) >= 2] if words else (cands if named else [])
        if keynote and any(e["facts"].get("kind") == "keynote" for e in cands):
            # "the keynotes on ...": the keynotes, not the sheet's general notes
            cands = [e for e in cands if e["facts"].get("kind") == "keynote"]
    if cands:
        best = max(score(e) for e in cands)
        cands = [e for e in cands if score(e) == best] if number else [e for e in cands if score(e) >= max(best - 1, 2 if words else 0)]
    cands.sort(key=lambda e: (v.number.get(sheet_of(e), "~"), str(e["facts"].get("heading") or ""), _order(e["facts"].get("key"))))
    out_notes = []
    for e in cands[:MAX_NOTES]:
        f = e["facts"]
        sid = sheet_of(e)
        raw = str(f.get("text") or "")
        out_notes.append({"note": e["label"], "number": f.get("key") or "", "sheet": v.number.get(sid, sid), "sheet_id": sid,
                          "heading": f.get("heading") or "", "kind": f.get("kind") or "", "text": _clean(raw),
                          "quote_verbatim": True, **({"may_be_cut": True} if len(raw) >= 2000 else {}),
                          "source": v.src((e.get("sources") or [None])[0], text=False),
                          **({"drawn_in_views": answers.view_words(answers.drawn_views(e, sid))
                              or [f"no tag of it is drawn on {v.number.get(sid, sid)}"]}
                             if f.get("kind") == "keynote" and answers.sheet_views(v, sid) else {})})
    # a question naming a view, floor or level of the notes' sheet: only the keynotes drawn in that view (a keynote
    # legend is shared by the sheet's views); the others are said, never presented as the view's
    out_notes, not_drawn, asked = view_notes(v, q, out_notes, [e["id"] for e in cands[:MAX_NOTES]])
    what = (f"{'keynote' if keynote else 'note'} {a['number']}" if number else "note matching that") + \
        (f" on {', '.join(v.number.get(s, s) for s in named)}" if named else "")
    if not out_notes and not_drawn:
        # the keynotes asked for are printed in the sheet's legend, but none is drawn in the view the question names
        say = (f"No {what} is drawn in {', '.join(asked)}: the sheet's keynote legend prints "
               f"{', '.join(n['number'] for n in not_drawn)}, whose tags are drawn elsewhere on the sheet or not at all.")
        return {"status": "partial", "query": q, "notes": [], "view_asked": asked, "notes_not_drawn_in_view": not_drawn,
                "say": say, "say_view": say, "missing": [say], "quote_verbatim": True, "looked_in": _COVERAGE,
                "sources": [], **answers._state(v)}
    if not out_notes:
        other = sorted({v.number.get(sheet_of(e), sheet_of(e)) for e in elsewhere})
        return {"status": "not_in_record", "query": q, "notes": [],
                "say": f"The record has no {what}." + (f" A note {a['number']} is printed on {', '.join(other[:8])}." if other else ""),
                "searched": _COVERAGE, "suggestions": other[:8], "looked_in": _COVERAGE, "sources": [], **answers._state(v)}
    sheets = sorted({n["sheet"] for n in out_notes})
    out = {"status": "ok", "query": q, "notes": out_notes, "quote_verbatim": True, "looked_in": _COVERAGE,
           "sources": [n["source"] for n in out_notes if n.get("source")][:answers.MAX_ITEMS], **answers._state(v)}
    if asked:
        out["view_asked"] = asked
        out["notes_not_drawn_in_view"] = not_drawn
        out["say_view"] = (f"{sum(n.get('kind') == 'keynote' for n in out_notes)} of the keynotes are drawn in {', '.join(asked)}"
                           + (f"; not drawn in it: {', '.join(n['number'] for n in not_drawn)}" if not_drawn else "")
                           + " (a keynote legend shared by the sheet's views applies to a view only where its tag is drawn).")
    if number and len(out_notes) > 1:
        out["ambiguous"] = (f"{len(out_notes)} notes numbered {a['number']}" + (f" on {', '.join(sheets)}" if len(sheets) > 1 else "")
                            + ": each is quoted; say which one you mean")
    if len(cands) > MAX_NOTES:
        out["more"] = len(cands) - MAX_NOTES
    return out


def view_notes(v, query: str, notes: list[dict], ids: list[str]) -> tuple[list[dict], list[dict], list[str]]:
    """(kept, not_drawn, asked views): keynotes split by the titled view a question names on their sheets. A note
    that is not a keynote, or on a sheet the asked views are not on, is kept as it is."""
    from . import answers
    sids = list(dict.fromkeys(n["sheet_id"] for n in notes if n.get("sheet_id")))
    asked = answers.views_named(v, query, sids) if sids else []
    if not asked:
        return notes, [], []
    kept, gone = [], []
    for n, eid in zip(notes, ids):
        e = v.E.get(eid) or {}
        if n.get("kind") != "keynote" or not any(a["sheet_id"] == n["sheet_id"] for a in asked) \
                or answers.view_fit(e, n["sheet_id"], asked) != "not":
            kept.append(n)
        else:
            gone.append({"number": n["number"], "sheet": n["sheet"], "text": n["text"][:300],
                         "drawn_in": n.get("drawn_in_views") or []})
    return kept, gone, [a["view"] for a in asked]


def _order(key) -> tuple:
    k = str(key or "")
    m = re.match(r"(\d+)", k)
    return (0, int(m.group(1)), k) if m else (1, 0, k)
