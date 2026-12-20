"""Questions from what the Plan Indexer read, for the trades the project bids (every trade, not only flooring).

The project record (project_record) already knows where the documents disagree or leave a gap: a tag drawn that no
schedule defines, a schedule row listed twice with different values, a sheet the drawing index lists that was not
uploaded, a door schedule with no hardware column. Most of those findings are noise to a given estimator (a column
header read as a code, "Room 10 PLUMBING PLAN", an electrician shown the room finish gaps), so this engine raises only
the ones that pass a trade gate and a sanity gate, phrased as the question an estimator would put to the architect,
with the sheet cited and options whose first one the estimate carries meanwhile (questions.engine_raise: never a gate).

Each finding is one question per trade (seven rooms without a finish are one question, not seven). A re-run withdraws
the questions whose finding is gone and keeps every answer (engine_drop / engine_raise are idempotent by title).
No model call; reads the record and the project's trades only.
"""
from __future__ import annotations

import re

ENGINE = "record"
TAGLIKE = re.compile(r"^[A-Z]{1,5}(?:[- ]?[A-Z]?[- ]?\d{1,3}[A-Z]?|-[A-Z]{1,2})$")
ntag = lambda s: re.sub(r"[\s\-._]+", "", str(s or "").upper())   # noqa: E731

# A bid trade whose set normally carries its own schedule; the missing schedule is worth asking about.
EXPECTED = {
    "doors": ("door schedule", "Section 08 11 13 / 08 14 16 and the door counts on the plans"),
    "windows": ("window schedule", "Section 08 51 13 / 08 53 13 and the window counts on the plans"),
    "plumbing": ("plumbing fixture schedule", "Division 22 and the fixture counts on the plans"),
    "mechanical": ("mechanical equipment schedule", "Division 23 and the equipment on the plans"),
    "electrical": ("lighting fixture schedule or panel schedule", "Division 26 and the fixture counts on the plans"),
    "flooring": ("room finish schedule or finish legend", "Division 09 and the finish plan"),
}
# The drawing designators each trade reads (A-101, P2.1, M-301, E1.0 ...).
DISCIPLINE = {
    "plumbing": ("P",), "mechanical": ("M", "H"), "electrical": ("E",), "low voltage": ("T", "E"), "fire alarm": ("FA", "E"),
    "fire sprinkler": ("FP", "FS", "F"), "concrete": ("S",), "structural steel": ("S",), "carpentry": ("S", "A"),
    "flooring": ("A", "I", "ID"), "paint": ("A", "I", "ID"), "drywall": ("A", "I", "ID"), "acoustical ceiling": ("A", "I", "ID"),
    "wall covering": ("A", "I", "ID"), "doors": ("A",), "windows": ("A",), "roofing": ("A",), "sitework": ("C", "L"),
    "landscaping": ("L",), "demolition": ("D", "AD", "MD", "ED", "PD"),
}
DISCIPLINE_NAME = {"A": "architectural", "I": "interiors", "ID": "interiors", "S": "structural", "M": "mechanical", "H": "HVAC",
                   "P": "plumbing", "E": "electrical", "T": "technology", "FA": "fire alarm", "FP": "fire protection",
                   "FS": "fire sprinkler", "F": "fire protection", "C": "civil", "L": "landscape", "D": "demolition",
                   "AD": "architectural demolition", "MD": "mechanical demolition", "ED": "electrical demolition",
                   "PD": "plumbing demolition"}
# A fact the record collects, by the trades that price it.
FACT_TRADES = {
    # (wall_sheathing is left out: its values come from nailing notes and stud sizes, never a real disagreement)
    "roof_system": ("roofing",), "insulation": ("insulation",),
    "vapor_retarder": ("concrete", "waterproofing"), "ceiling_height": ("drywall", "acoustical ceiling"),
    "floor_finish": ("flooring",), "slab_thickness": ("concrete",), "roof_slope": ("roofing",),
}
# A value read from a rating, density, spacing or nailing note is not the assembly's stated value.
NOT_THE_VALUE = re.compile(r"DENSITY|\bPCF\b|\bNAIL|\bSPACING|\bO\.?C\.?\b|@|RATING|\bMIN(?:IMUM)?\.? (?:OF|DENSITY)", re.I)
NOT_A_ROOM = re.compile(r"\bPLAN\b|\bFLOOR\b(?!\s*\d)|\bLEVEL\b|\bSHEET\b|\bSCHEDULE\b|\bNOTES?\b|\bDETAIL|\bELEVATION|\bSECTION", re.I)


def _cite(src: dict | None, text: str = "") -> dict | None:
    if not src or not src.get("sheet_id"):
        return None
    box = src.get("bbox_norm")
    out = {"sheet_id": src["sheet_id"], "text": (text or src.get("text") or "")[:200]}
    if isinstance(box, (list, tuple)) and len(box) == 4:
        out["bbox_norm"] = list(box)
        out["highlights"] = [list(box)]
    return out


def _sheet_no(entities: dict, sheet_id: str) -> str:
    ent = entities.get(f"sheet:{sheet_id}") or entities.get(f"sheet:{str(sheet_id).removesuffix('#1')}") or {}
    num = str((ent.get("facts") or {}).get("number") or "").strip()
    return num or str(ent.get("label") or "").split(" — ")[0].strip() or str(sheet_id)


def _family(key: str) -> str:
    m = re.match(r"^([A-Z]{1,4})(?:[- ]?[A-Z]{0,2}[- ]?)\d", str(key or "").upper())
    return m.group(1) if m else ""


def findings(record: dict, scope: dict, bid: set[str]) -> list[dict]:
    """The questions this record supports for the bid trades: [{trade, title, context, options, citations}]."""
    entities = (record or {}).get("entities") or {}
    unresolved = (record or {}).get("unresolved") or []
    trades = {t["trade"]: t for t in (scope or {}).get("trades") or []}
    has_tables = bool((scope or {}).get("tables_read"))
    out: list[dict] = []

    # 1. A bid trade whose own schedule is not in the set — only when the set carries that trade's drawings (E-sheets for
    #    electrical). A mechanical or finishes set with no E-sheets was asked where its electrical bid prices from (trade
    #    walk 2026-12-11): the company's other trades are not this set's question.
    issued = {m.group(1) for k, e in entities.items() if k.startswith("sheet:")
              for m in [re.match(r"^([A-Z]{1,2})[-\s]?\d", _sheet_no(entities, k[6:]).upper())] if m}
    for t in sorted(bid):
        if t not in EXPECTED or not has_tables:
            continue
        if not issued & set(DISCIPLINE.get(t, ())):
            continue
        if trades.get(t, {}).get("tables"):
            continue
        what, fallback = EXPECTED[t]
        out.append({"trade": t, "title": f"There is no {what} in the set. What does the {t} bid price from?",
                    "context": f"The Plan Indexer read {scope.get('tables_read')} tables on {scope.get('sheets_read')} sheets "
                               f"and none of them is a {what}.",
                    "options": [(f"Price from {fallback}", "Say on the proposal that no schedule was issued."),
                                (f"Ask the architect for the {what}", "Send it as an RFI before pricing."),
                                ("Carry an allowance", "State the allowance and its basis on the proposal.")],
                    "citations": []})

    # 2. Sheets the drawing index lists that were not uploaded: one question per drawing discipline (A, M, P ...) that a bid
    #    trade reads, naming the trades — not one per trade, which asked the same thing about the A-sheets four times.
    missing: dict[str, dict] = {}
    for u in unresolved:
        if u.get("kind") != "index_sheet_missing":
            continue
        m = re.search(r"lists (\S+)\s+(.*?), which is not", u.get("why") or "")
        if not m:
            continue
        num = m.group(1)
        # the index line can run into the next sheet's number ("Partition Types M1.3"): cut it
        title = re.sub(r"\s+[A-Z]{1,2}-?\d[\d.]*[A-Z]?$", "", m.group(2).strip())
        des = re.match(r"^([A-Z]{1,2})", num.upper())
        if not des:
            continue
        readers = [t for t in bid if des.group(1) in DISCIPLINE.get(t, ())]
        if not readers:
            continue
        g = missing.setdefault(des.group(1), {"rows": set(), "trades": []})
        g["rows"].add((num, title))
        g["trades"] += [t for t in readers if t not in g["trades"]]
    for d, g in missing.items():
        rows = sorted(g["rows"])
        name = DISCIPLINE_NAME.get(d, f"{d}-series")
        listed = "; ".join(f"{n} {ti.title()}" for n, ti in rows[:8]) + ("…" if len(rows) > 8 else "")
        word = f"{name} sheet" if len(rows) == 1 else f"{len(rows)} {name} sheets"
        trades_txt = ", ".join(g["trades"][:-1]) + (" and " if len(g["trades"]) > 1 else "") + g["trades"][-1]
        out.append({"trade": g["trades"][0], "title": f"The drawing index lists {word} that were not issued. Are they part of this bid?",
                    "context": f"Read for {trades_txt}. Listed on the drawing index, not in the uploaded set: {listed}.",
                    "options": [("Bid from the sheets in hand", "Exclude what the missing sheets show and say so on the proposal."),
                                ("Ask for the missing sheets", "Send it as an RFI; price once they arrive."),
                                ("They are not in this package", "The index covers other bid packages.")],
                    "citations": []})

    # 3. A tag drawn in a bid trade's tag family that its schedule does not define (P-8 drawn, P-1..P-7 scheduled).
    families: dict[str, tuple[str, dict]] = {}
    for t in bid:
        for g in trades.get(t, {}).get("tables") or []:
            for r in g["rows"]:
                fam = _family(r.get("key"))
                if fam and len(fam) >= 1:
                    families.setdefault(fam, (t, g))
    for u in unresolved:
        if u.get("kind") != "code_without_row":
            continue
        ent = entities.get(u.get("entity_id")) or {}
        code = str(ent.get("key") or "")
        fam = _family(code)
        if not fam or fam not in families or not TAGLIKE.match(code.upper()):
            continue
        t, g = families[fam]
        src = next(iter(ent.get("sources") or []), None)
        where = _sheet_no(entities, (src or {}).get("sheet_id") or (ent.get("sheet_ids") or [""])[0])
        keys = [r["key"] for r in g["rows"]]
        out.append({"trade": t, "title": f"{code} is drawn on {where} but the {g['title'].lower()} does not list it. What is {code}?",
                    "context": f"The {g['title'].lower()} on {g['sheet_number'] or 'the schedule sheet'} lists "
                               f"{', '.join(keys[:8])}{'…' if len(keys) > 8 else ''}; {code} is not among them.",
                    "options": [(f"Price {code} like the closest scheduled item", "State the assumption on the proposal."),
                                ("Ask the engineer what it is", "Send it as an RFI."),
                                (f"Leave {code} out", "Exclude it on the proposal.")],
                    "citations": [c for c in [_cite(src, code)] if c]})

    # 4. One scheduled tag with two different values (UHE-2 in RR 104 and in ADA RR 102).
    tag_trade = {ntag(r["key"]): (t, g) for t in bid for g in trades.get(t, {}).get("tables") or [] for r in g["rows"]}
    for c in (record or {}).get("conflicts") or []:
        about = str(c.get("about") or "")
        if not about.startswith("code:") or c.get("field") != "definition":
            continue
        vals = c.get("values") or []
        texts = [str(v.get("value") or "") for v in vals]
        if any(re.match(r"^[A-Z0-9][A-Z0-9 \-]{0,12}:", x) and not re.match(r"^[A-Z ]{2,20}:", x) for x in texts):
            continue                       # "RTU-G: 6.59": a per-unit table read sideways, not a conflict
        code = about.split(":", 1)[1]
        hit = tag_trade.get(ntag(code))
        if not hit or len({ntag(x) for x in texts}) < 2:
            continue
        t, g = hit
        shown = next((r["key"] for r in g["rows"] if ntag(r["key"]) == ntag(code)), code)
        field = texts[0].split(":", 1)[0].title() if ":" in texts[0] else "value"
        parts = [x.split(":", 1)[1].strip() if ":" in x else x for x in texts]
        out.append({"trade": t, "title": f"{shown} is scheduled twice with a different {field.lower()} ({' / '.join(parts[:3])}). Which is it?",
                    "context": f"The {g['title'].lower()} lists {shown} more than once: " + "; ".join(texts[:3]) + ".",
                    "options": [(f"One {shown}, {parts[0]}", "Count it once."),
                                (f"Two units, one at each", "Count each listing."),
                                ("Ask the engineer", "Send it as an RFI.")],
                    "citations": [x for x in (_cite(v.get("source"), shown) for v in vals[:3]) if x]})

    # 5. A fact the drawings state two ways, for the trade that prices it.
    for c in (record or {}).get("conflicts") or []:
        about = str(c.get("about") or "")
        if not about.startswith("fact:"):
            continue
        fact = about.split(":", 1)[1]
        ts = [t for t in FACT_TRADES.get(fact, ()) if t in bid]
        vals = [v for v in c.get("values") or [] if not NOT_THE_VALUE.search(str(v.get("qualifier") or ""))]
        texts = [str(v.get("value") or "").strip() for v in vals]
        norm = [re.sub(r"[^a-z0-9]", "", x.lower()) for x in texts]
        if len(vals) < 2:
            continue
        if not ts or len(set(norm)) < 2 or any(a and b and (a in b or b in a) for i, a in enumerate(norm) for b in norm[i + 1:]):
            continue
        name = fact.replace("_", " ")
        wheres = [_sheet_no(entities, (v.get("source") or {}).get("sheet_id") or "") for v in vals]
        said = "; ".join(f"{x} on {w}" for x, w in list(zip(texts, wheres))[:3])
        out.append({"trade": ts[0], "title": f"The drawings give the {name} two ways ({texts[0]} / {texts[1]}). Which governs?",
                    "context": f"{said[0].upper() + said[1:]}.",
                    "options": [(texts[0], f"As shown on {wheres[0]}."), (texts[1], f"As shown on {wheres[1]}."),
                                ("Ask the architect", "Send it as an RFI.")],
                    "citations": [x for x in (_cite(v.get("source")) for v in vals[:3]) if x]})

    # 6. Rooms with no floor finish, for a flooring bid with a finish schedule in hand.
    if "flooring" in bid and any(g.get("kind") == "room_finish" for g in trades.get("flooring", {}).get("tables") or []):
        rooms, cites = [], []
        for u in unresolved:
            if u.get("kind") != "room_without_finish":
                continue
            ent = entities.get(u.get("entity_id")) or {}
            label = str(ent.get("label") or "").strip()
            if not label or NOT_A_ROOM.search(label):
                continue
            rooms.append(label.title())
            c = _cite(next(iter(ent.get("sources") or []), None), label)
            if c and len(cites) < 6:
                cites.append(c)
        if rooms:
            n = len(rooms)
            out.append({"trade": "flooring", "title": f"{n} room{'s have' if n > 1 else ' has'} no floor finish in the finish schedule. What goes down there?",
                        "context": "No room finish entry, finish plan callout or legend hatch for: " + ", ".join(rooms[:10]) + ("…" if n > 10 else "") + ".",
                        "options": [("Carry the adjoining space's finish", "State it per room on the proposal."),
                                    ("Ask the architect", "Send it as an RFI."),
                                    ("Exclude those rooms", "Say so on the proposal.")],
                        "citations": cites})

    # 7. A door schedule without hardware.
    if "doors" in bid:
        openings = [entities.get(u.get("entity_id")) or {} for u in unresolved if u.get("kind") == "opening_without_hardware_set"]
        if openings:
            marks = [str(o.get("key") or "") for o in openings]
            src = next((s for o in openings for s in o.get("sources") or []), None)
            out.append({"trade": "doors", "title": f"The door schedule has no hardware column. Which hardware goes on the {len(marks)} openings?",
                        "context": f"Openings {', '.join(marks[:12])}{'…' if len(marks) > 12 else ''} have no hardware set named on the schedule.",
                        "options": [("Price hardware from the specification", "Section 08 71 00, one set per opening type."),
                                    ("Ask for the hardware schedule", "Send it as an RFI."),
                                    ("Exclude finish hardware", "Say so on the proposal.")],
                        "citations": [c for c in [_cite(src, "Door schedule")] if c]})
    return out


def sync(model, record: dict, scope: dict, bid: set[str]) -> bool:
    """Raise this record's questions on the model and withdraw the ones no longer found; True when anything changed."""
    from modules.estimator_guide import questions as Q
    before = {(q.id, q.context, len(q.citations)) for q in model.questions if q.source == f"engine:{ENGINE}"}
    keep = set()
    for f in findings(record, scope, bid):
        q = Q.engine_raise(model, ENGINE, f["title"], f["context"], f["options"], relates_to={"trade": [f["trade"]]})
        q.citations = [c for c in (Q.clean_citation(x) for x in f["citations"]) if c]
        keep.add(q.id)
    Q.engine_drop(model, ENGINE, keep)
    after = {(q.id, q.context, len(q.citations)) for q in model.questions if q.source == f"engine:{ENGINE}"}
    return before != after
