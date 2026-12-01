"""What the set prints about a construction or a product, found in every printed text the record holds (2026-10-28).

assembly_facts   "what's the exterior wall construction", "roof assembly at the canopy", "what is detail 2/A4.1 made
                 of": the assembly entities (project_record/details.py) whose title names that construction, each with
                 its printed callouts in printed order and their sources, the sheets that reference it and the notes /
                 legend entries / schedule rows that print the construction's words. Never "no sheet states it" when a
                 sheet does.
product_facts    "what are the translucent panels", "who makes the ACM panel system", "Kalwall": every printed mention
                 of a product or system name: specification sections and their products, basis-of-design / "or equal"
                 lines on the drawings, legend entries, keynotes and notes, detail callouts and schedule rows, each with
                 its sheet (and detail) and box. A schedule that does not name the product never stands in for it.

Both read the record only; a phrase is matched by its distinctive words (singular and plural alike), so "metal wall
panels" finds "PFN. METAL WALL PANELS BY PRE-ENGINEERED METAL BUILDING MANUFACTURER" and nothing that merely says WALL.
"""
from __future__ import annotations

import re
from pathlib import Path

from .schema import canonical

MAX_ASSEMBLIES = 8
MAX_MENTIONS = 30

# question words and words that name no product or construction on their own
_STOP = {"WHAT", "WHATS", "WHICH", "WHO", "WHERE", "WHEN", "HOW", "DOES", "THE", "ARE", "IS", "FOR", "AND", "WITH", "THAT",
         "THIS", "THESE", "THOSE", "THERE", "ANY", "USED", "USE", "MAKES", "MAKE", "MADE", "MANUFACTURER", "MANUFACTURERS",
         "BRAND", "MODEL", "PRODUCT", "PRODUCTS", "SPECIFIED", "SPEC", "SPECS", "CALLED", "OUT", "SHOWN", "DRAWINGS",
         "DRAWING", "PLANS", "PLAN", "SHEET", "SHEETS", "SET", "PROJECT", "TELL", "ABOUT", "GIVE", "SHOW", "LIST", "FIND",
         "LOOK", "ALL", "EVERY", "TYPE", "KIND", "WHERE", "PRINTED", "NOTED", "SAY", "SAYS", "INFO", "INFORMATION",
         "DETAILS", "PLEASE", "CAN", "YOU", "OUR", "THEY", "THEM", "HAVE", "HAS", "FROM", "INTO", "ONTO", "OVER", "UNDER",
         "WHAT'S", "IT'S", "ITS", "BEING", "GOING", "GET", "NEED", "KNOW", "LEVEL", "LEVELS", "FIRST", "SECOND", "THIRD",
         "FOURTH", "GROUND", "UPPER", "LOWER", "REQUIRED", "DONE", "HAPPENING", "WILL", "WOULD", "SHOULD", "BUILDING"}
# words that complete a product phrase but name nothing alone ("translucent panel SYSTEM")
_GENERIC = {"SYSTEM", "SYSTEMS", "ASSEMBLY", "ASSEMBLIES", "MATERIAL", "MATERIALS", "UNIT", "UNITS", "ITEM", "ITEMS",
            "FINISH", "FINISHES", "CONSTRUCTION", "LAYER", "LAYERS", "BUILDUP", "BUILD", "COMPOSITION", "SECTION",
            "SECTIONS", "DETAIL", "WORK", "TYPICAL", "TYP", "EXTERIOR", "INTERIOR", "NEW", "EXISTING", "COLOR", "COLOUR"}
_CONSTRUCTION = re.compile(r"\bconstruct\w*|\bassembl(?:y|ies)\b|\bbuild[\s-]?ups?\b|\blayers?\b|\bcomposition\b|"
                           r"\bmade\s+(?:of|up)\b|\bconsists?\s+of\b|\bsections?\b|\bdetails?\b|\bhow\s+is\b.{0,40}\b(?:built|"
                           r"framed|constructed|assembled|detailed)\b|\bmaterials?\b", re.I)
# the construction a question names → the assembly kinds of details.py
ASK_KINDS = (
    ("canopy", re.compile(r"\bcanop(?:y|ies)\b|\bawnings?\b|\bporte\s+cochere\b|\bcovered\s+(?:entry|walk)", re.I)),
    ("parapet", re.compile(r"\bparapets?\b|\bcoping\b", re.I)),
    ("roof", re.compile(r"\broof(?:ing|s)?\b|\beaves?\b|\brake\b", re.I)),
    ("wall", re.compile(r"\bwalls?\b|\bveneer\b|\bcavity\b|\bpartitions?\b|\bcladding\b|\bfa[cç]ade\b|\bstorefront\b|"
                        r"\bcurtain\s*wall\b", re.I)),
    ("ceiling", re.compile(r"\bceilings?\b|\bsoffits?\b|\bbulkheads?\b", re.I)),
    ("floor", re.compile(r"\bfloors?\b(?!\s*plan)|\bslabs?\b|\bstoops?\b|\bbalcon(?:y|ies)\b", re.I)),
    ("foundation", re.compile(r"\bfoundations?\b|\bfootings?\b|\bgrade\s+beams?\b|\bstem\s+walls?\b", re.I)),
    ("stair", re.compile(r"\bstairs?\b(?=.{0,30}\b(?:section|detail|construction|assembly|built|made)\b)", re.I)),
    ("section", re.compile(r"\bbuilding\s+sections?\b", re.I)),
)
ASSEMBLY_ASK = re.compile(
    r"\b(?:wall|roof|canopy|canopies|parapet|soffit|ceiling|floor|slab|foundation|footing|eave|veneer|cavity\s+wall|exterior\s+wall|"
    r"partition|cladding|fa[cç]ade|storefront|curtain\s*wall|balcony|stoop|stair)s?\b(?![\s-]*(?:plans?|finish(?:es)?|schedule|"
    r"legend|tiles?|heights?|types?\s+(?:of|on)\s+the\s+(?:finish|ceiling)))"
    r".{0,40}?\b(?:construction|constructed|assembl(?:y|ies)|section|build[\s-]?ups?|layers?|composition|made\s+(?:of|up)|"
    r"consists?\s+of|built|detail(?:ed|s)?|framing)\b"
    r"|\b(?:construction|assembly|build[\s-]?up|composition|layers?|section|detail)\s+(?:of|for|at|on)\s+(?:the\s+)?"
    r"(?:[\w'-]+\s+){0,3}?(?:wall|roof|canopy|canopies|parapet|soffit|ceiling|floor|slab|foundation|footing|eave|veneer|"
    r"partition|storefront|balcony|stoop)s?\b"
    r"|\bwhat(?:'s|\s+is|\s+are)\s+(?:the\s+)?(?:exterior\s+)?(?:wall|roof|canopy|parapet|soffit)s?\s+(?:made\s+of|built\s+of)\b"
    r"|\bwhat\s+(?:is|does)\s+(?:in\s+)?detail\s+[A-Z0-9-]{1,4}\s*/\s*[A-Z]{1,3}[-.]?\d"
    r"|\b(?:detail|section)\s+[A-Z0-9-]{1,4}\s*/\s*[A-Z]{1,3}[-.]?\d{1,3}(?:\.\d{1,2})?[A-Z]?\b"
    r"|^\s*(?:what(?:'s|\s+is|\s+are|\s+does)|show|describe|tell\s+me\s+about)\b.{0,60}\b(?:details?|sections?)\b\s*"
    r"(?:\?|$|\bshow|\bsay|\bat\b|\bfor\b|\bof\b|@)", re.I)
_REF = re.compile(r"\b(?:detail\s+|section\s+)?([A-Z]?-?\d{1,2}[A-Z]?|[A-Z]{1,2}-\d{1,2})\s*/\s*([A-Z]{1,3}[-.]?\d{1,3}(?:\.\d{1,2})?[A-Z]?)\b|"
                  r"\bdetail\s+([A-Z0-9-]{1,4})\s+(?:on|of)\s+(?:sheet\s+)?([A-Z]{1,3}[-.]?\d{1,3}(?:\.\d{1,2})?[A-Z]?)\b", re.I)


# one stem for the spellings of one word ("demolition" asks for DEMOLISH, "flooring" for FLOOR)
_SAME = {"DEMOLITION": "DEMO", "DEMOLISH": "DEMO", "DEMOLISHED": "DEMO", "REMOVE": "DEMO", "REMOVED": "DEMO",
         "REMOVAL": "DEMO", "REMOVING": "DEMO", "FLOORING": "FLOOR", "ROOFING": "ROOF", "COLOUR": "COLOR",
         "MANUFACTURER": "MFR", "MANUF": "MFR", "MFG": "MFR"}


def stem(word: str) -> str:
    w = re.sub(r"[^A-Z0-9]", "", str(word or "").upper())
    if w in _SAME:
        return _SAME[w]
    if len(w) > 4 and w.endswith("IES"):
        w = w[:-3] + "Y"
    elif len(w) > 3 and w.endswith("ES") and w[-3] in "SXZH":
        w = w[:-2]
    elif len(w) > 3 and w.endswith("S") and not w.endswith("SS"):
        w = w[:-1]
    return _SAME.get(w, w)


def _words(text) -> list[str]:
    return [stem(w) for w in re.findall(r"[A-Za-z][A-Za-z0-9'&/-]*", str(text or "")) for w in re.split(r"[/&-]", w) if w]


def ask_words(query: str, extra_stop=()) -> tuple[list[str], list[str]]:
    """(distinctive, generic) stems of a question: the words that name the thing asked, less question words."""
    stop = {stem(w) for w in _STOP | set(extra_stop)}
    toks = [w for w in _words(query) if len(w) >= 3 and w not in stop]
    generic = {stem(w) for w in _GENERIC}
    dist = list(dict.fromkeys(w for w in toks if w not in generic))
    gen = list(dict.fromkeys(w for w in toks if w in generic))
    return dist, gen


def _has_all(text_stems: set, words) -> bool:
    return all(w in text_stems for w in words)


# ── every printed text, once ────────────────────────────────────────────────

def texts(v) -> list[dict]:
    """Every printed text of the record with its kind, sheet and source: notes and keynotes, legend entries, scope keys,
    schedule rows (title + cells), detail / assembly titles and callouts, specification sections and their products,
    drawing products (basis of design / or equal lines), specification clauses printed on sheets. Cached on the view."""
    cache = v.__dict__.get("_printed_texts")
    if cache is not None:
        return cache
    out = []
    sheet_nos = {canonical(n) for n in v.number.values() if n}
    index_kinds = {"sheet_index", "revisions", "title_block", "non_schedule"}

    def an_index(text) -> bool:
        """A drawing index line or list (sheet numbers and titles), not a mention of the thing."""
        titled = bool(re.search(r"\bPLANS?\b|\bSHEET\b|\bINDEX\b|\bELEVATIONS?\b|\bDETAILS\b", text))
        if len(re.findall(r"\bPLAN\b", text)) >= 2:
            return True         # several sheet titles in a row
        if titled and re.match(r"^[A-Z]{1,3}[-.]?\d{1,3}(?:\.\d{1,2})?[A-Z]{0,2}\s+[A-Z]", text):
            return True         # "T011G GENERAL AVIATION TERMINAL FIRST FLOOR DEMOLITION PLAN"
        return titled and any(canonical(t) in sheet_nos
                              for t in re.findall(r"\b[A-Z]{1,3}[-.]?\d{1,3}(?:\.\d{1,2})?[A-Z]?\b", text))

    def add(kind, text, sid, src, **extra):
        text = " ".join(str(text or "").split())
        if text and kind in ("note", "drawing_product", "schedule_row", "spec_clause") and an_index(text.upper()):
            return
        if text:
            out.append({"kind": kind, "text": text, "sheet_id": sid or "", "src": src, **extra})
    for e in v.E.values():
        k, f = e["kind"], e.get("facts") or {}
        src = (e.get("sources") or [None])[0]
        sid = (e.get("sheet_ids") or [""])[0]
        if k == "note":
            add("keynote" if f.get("kind") == "keynote" else "note", f.get("text"), sid, src, heading=f.get("heading") or "",
                number=f.get("key") or "", eid=e["id"])
        elif k == "legend":
            add("legend", " ".join(str(x) for x in (f.get("code"), f.get("description")) if x), sid, src,
                heading=f.get("legend_title") or "", eid=e["id"])
        elif k == "scope_key":
            add("scope_key", f.get("description"), sid, src, eid=e["id"])
        elif k == "row":
            sched = v.E.get(f.get("schedule") or "") or {}
            if (sched.get("facts") or {}).get("kind") in index_kinds | {"keynotes"}:
                continue        # an index, or a keynote legend row (its keynote is a note entity of its own)
            cells = f.get("cells") or {}
            add("schedule_row", " · ".join(f"{c}: {x}" for c, x in cells.items() if str(x or "").strip()), sid, src,
                heading=(sched.get("facts") or {}).get("title") or f.get("table_title") or "", eid=e["id"], row=f.get("key"))
        elif k in ("detail", "assembly"):
            add(k + "_title", f.get("title"), f.get("sheet"), src, ref=f.get("ref"), heading=f.get("title"), eid=e["id"])
            for c in f.get("callouts") or []:
                add(k + "_callout", c.get("text"), f.get("sheet"), {"sheet_id": f.get("sheet"), "bbox_norm": c.get("bbox"),
                                                                    "text": c.get("text")},
                    ref=f.get("ref"), heading=f.get("title"), eid=e["id"])
        elif k == "spec":
            add("spec_section", f"{f.get('number') or e['key']} {f.get('title') or ''}", sid, src, eid=e["id"],
                section=f.get("number") or e["key"])
            for p in f.get("products") or []:
                t = p.get("text") if isinstance(p, dict) else p
                add("spec_product", t, sid, src, eid=e["id"], section=f.get("number") or e["key"],
                    role=(p.get("role") if isinstance(p, dict) else "") or "")
    specs = ((v.r.get("parts") or {}).get("plans") or {}).get("sheet_specs") or {}
    for p in specs.get("drawing_products") or []:
        if re.search(r"\bSHEET\b|\bINDEX\b|\bDRAWINGS?\b", str(p.get("heading") or ""), re.I):
            continue            # a drawing index line read as a code list
        add("drawing_product", p.get("text"), p.get("sheet"), {"sheet_id": p.get("sheet"), "bbox_norm": p.get("bbox"),
                                                                "text": p.get("text")},
            heading=p.get("heading") or "", code=p.get("code") or "", basis_of_design=bool(p.get("basis_of_design")))
    for c in specs.get("clauses") or []:
        add("spec_clause", c.get("text"), c.get("sheet"), {"sheet_id": c.get("sheet"), "bbox_norm": c.get("bbox"),
                                                            "text": c.get("text")}, section=c.get("section") or "")
    for x in out:
        x["stems"] = set(_words(x["text"])) | set(_words(x.get("heading") if x["kind"] in ("legend", "schedule_row") else ""))
    v.__dict__["_printed_texts"] = out
    return out


_ORDER = {"spec_product": 0, "drawing_product": 1, "legend": 2, "spec_section": 3, "assembly_callout": 4, "detail_callout": 4,
          "assembly_title": 5, "detail_title": 5, "keynote": 6, "note": 7, "scope_key": 8, "schedule_row": 9, "spec_clause": 10}


def mentions(v, words, generic=(), kinds=None, limit: int = MAX_MENTIONS) -> list[dict]:
    """Every printed text holding all of ``words`` (stems), grouped by the text as printed (one line repeated on 12
    sheets is one mention with 12 sheets): [{kind, text, sheets[], sources[], heading, ref, section}], the
    specification and product lines first. Generic words rank a mention higher but are not required."""
    if not words:
        return []
    groups: dict = {}
    for x in texts(v):
        if kinds and x["kind"] not in kinds:
            continue
        if not _has_all(x["stems"], words):
            continue
        key = (x["kind"].split("_")[0], canonical(x["text"])[:200])
        g = groups.get(key)
        sheet = v.number.get(x["sheet_id"], x["sheet_id"]) if x["sheet_id"] else ""
        if g is None:
            g = groups[key] = {"kind": x["kind"], "text": x["text"][:400], "sheets": [], "sources": [],
                               **{k: x[k] for k in ("heading", "ref", "section", "number", "code", "role", "row")
                                  if x.get(k)},
                               "_rank": (_ORDER.get(x["kind"], 11), -sum(w in x["stems"] for w in generic), len(x["text"]))}
            if x.get("basis_of_design"):
                g["basis_of_design"] = True
            if x.get("eid"):
                g["id"] = x["eid"]
                tied = [v.label(lk["to"]) for lk in v.outs(x["eid"], "located_in", "room")]
                if tied:
                    g["rooms"] = tied[:12]      # the rooms a keynote's tags sit in / a note names
                drawn = [v.number.get(s, s) for s in ((v.E.get(x["eid"]) or {}).get("facts") or {}).get("plan_sheets") or []]
                if drawn:
                    g["drawn_on"] = drawn[:12]  # the plans a keynote's tags are printed on
                from .answers import drawn_views, view_words
                dv = view_words(drawn_views(v.E.get(x["eid"]) or {}))
                if dv:
                    g["drawn_in_views"] = dv[:12]   # the titled views its tags are drawn in (a shared legend is not)
        if sheet and sheet not in g["sheets"]:
            g["sheets"].append(sheet)
        if len(g["sources"]) < 4 and x.get("src"):
            s = v.src(x["src"], text=False)
            if s:
                g["sources"].append(s)
    out = sorted(groups.values(), key=lambda g: g["_rank"])
    for g in out:
        g.pop("_rank", None)
    return out[:limit]


# ── product_facts ───────────────────────────────────────────────────────────

_MAKER = re.compile(r"\bOR\s+(?:AN?\s+)?(?:APPROVED\s+)?EQUAL\b|\bBASIS\s+OF\s+DESIGN\b|\bMANUFACTURER\s*:|\bMFR\.?\s*:|"
                    r"\bMODEL\s*(?:NO\.?|#|:)|\bAS\s+MANUFACTURED\s+BY\b|\bBY\s+[A-Z][A-Za-z&.]+\s+(?:INC|CORP|CO|LLC)\b", re.I)
_PRODUCT_COVERAGE = ["specification sections and their products", "basis-of-design / or-equal lines on the drawings",
                     "legend entries", "keynotes and notes", "detail and section callouts", "schedule rows"]


def product_facts(project_id: str, query: str, *, project_dir: Path | None = None) -> dict:
    """Every printed mention of the product or system a question names (see the module doc)."""
    from . import answers
    v = answers._View(answers._record(project_id, project_dir))
    q = " ".join(str(query or "").split())
    # a level the question names ("on the second floor") is where the thing is, not a word it prints
    words, generic = ask_words(answers.strip_levels(q) if answers.levels_named(q) else q)
    if not words:
        words, generic = generic, []
    found = mentions(v, words, generic)
    absent = []
    if not found and len(words) > 1:
        # a word the set never prints ("being", a level word) drops out; a distinctive word it never prints is said,
        # and the rest are matched only when at least two remain (one word alone names too much)
        counts = {w: sum(w in x["stems"] for x in texts(v)) for w in words}
        absent = [w for w in words if not counts[w]]
        present = [w for w in words if counts[w]]
        if len(present) >= 2 or (present and len(words) == 2 and not absent):
            rare = sorted(present, key=lambda w: counts[w])[:2] if len(present) > 2 else present
            found = mentions(v, rare, generic)
            words = rare if found else words
    if not found:
        return {**answers._not_in_record("No printed mention of", q, _PRODUCT_COVERAGE), "looked_in": _PRODUCT_COVERAGE,
                "words": words, **({"words_never_printed": absent} if absent else {}), **answers._state(v)}
    if absent:
        extra_absent = {"words_never_printed": absent}
    else:
        extra_absent = {}
    sheets = sorted({s for m in found for s in m["sheets"]})
    extra = {}
    if re.search(r"\bwho\s+(?:makes|manufactures|supplies)|\bmanufacturer|\bbrand\b|\bmake\s+(?:of|for)\b|\bmodel\b", q, re.I) \
            and not any(m["kind"] in ("spec_product", "drawing_product") or _MAKER.search(m["text"]) for m in found):
        # a maker asked for, none printed with it: said, never guessed from the generic words
        extra["say"] = ("No manufacturer or product name is printed with it in the record; the mentions below are what the "
                        "set prints about it (the specification section for it, if the project manual is indexed, may "
                        "name one).")
    found, split = view_mentions(v, q, found)
    extra.update(split)
    return {"status": "ok", "query": q, "words": words, "mentions": found, "sheets": sheets, **extra, **extra_absent,
            "sources": [s for m in found for s in m["sources"][:1]][:answers.MAX_ITEMS], "looked_in": _PRODUCT_COVERAGE,
            **answers._state(v)}


def view_mentions(v, query: str, found: list[dict]) -> tuple[list[dict], dict]:
    """Keynote mentions split by the titled view a question names on their sheets ("second floor ceiling demo" on a
    sheet printing a first and a second floor ceiling plan with one keynote legend): the keynotes whose tags are not
    drawn in that view are listed apart, never presented as the view's. (mentions, extra fields)."""
    from . import answers
    keyed = [(m, v.E.get(m.get("id") or "") or {}) for m in found if m["kind"] == "keynote" and m.get("id")]
    sids = list(dict.fromkeys((e.get("sheet_ids") or [""])[0] for _, e in keyed if e))
    asked = answers.views_named(v, query, [s for s in sids if s]) if sids else []
    if not asked:
        return found, {}
    gone = []
    for m, e in keyed:
        sid = (e.get("sheet_ids") or [""])[0]
        if any(a["sheet_id"] == sid for a in asked) and answers.view_fit(e, sid, asked) == "not":
            gone.append(m)
    # every keynote drawn in the asked view, whether or not it prints the question's words
    drawn = []
    for e in answers._kind(v, "note"):
        sid = (e.get("sheet_ids") or [""])[0]
        if e["facts"].get("kind") == "keynote" and any(a["sheet_id"] == sid for a in asked) \
                and answers.view_fit(e, sid, asked) == "in":
            drawn.append({"number": e["facts"].get("key") or "", "sheet": v.number.get(sid, sid), "text": e["facts"].get("text") or "",
                          "drawn_in": answers.view_words(answers.drawn_views(e, sid)), "quote_verbatim": True,
                          "source": v.src((e.get("sources") or [None])[0], text=False)})
    drawn.sort(key=lambda d: (d["sheet"], str(d["number"])))
    names = ", ".join(a["view"] for a in asked)
    extra = {"view_asked": [a["view"] for a in asked], **({"keynotes_drawn_in_view": drawn[:24]} if drawn else {})}
    say = (f"Keynotes drawn in {names}: {', '.join(str(d['number']) for d in drawn[:24])}." if drawn else
           f"No keynote tag of the record is drawn in {names}.")
    if not gone:
        return found, {**extra, "say_view": say}
    return [m for m in found if m not in gone], {
        **extra,
        "keynotes_not_drawn_in_view": [{"number": m.get("number"), "sheets": m.get("sheets"), "text": m["text"][:300],
                                        "drawn_in": m.get("drawn_in_views") or []} for m in gone],
        "say_view": (f"{say} Keynotes of the same legend not drawn in it: {', '.join(str(m.get('number')) for m in gone)} "
                     "(their tags are drawn in another view of the sheet, or not at all); they are not this view's.")}


# ── assembly_facts ──────────────────────────────────────────────────────────

_ASSEMBLY_COVERAGE = ["wall / roof / canopy / floor / ceiling / foundation sections and details (their titles and every "
                      "printed callout)", "the sheets that reference those details", "notes, legend entries and schedule "
                      "rows that print the construction's words"]


def asked_kinds(query: str) -> list[str]:
    return [k for k, rx in ASK_KINDS if rx.search(query or "")]


def _ref(query: str):
    m = _REF.search(query or "")
    if not m:
        return None
    return canonical(m.group(1) or m.group(3)), canonical(m.group(2) or m.group(4))


def _assembly_view(v, e, why_words=()) -> dict:
    f = e["facts"]
    out = {"id": e["id"], "kind": e["kind"], "ref": f.get("ref"), "title": f.get("title"),
           "sheet": f.get("sheet_number") or v.number.get(f.get("sheet") or "", ""), "sheet_id": f.get("sheet"),
           "assembly_kinds": f.get("assembly_kinds") or [], "scale": f.get("scale"),
           "layers": [{"text": c["text"], "source": v.src({"sheet_id": f.get("sheet"), "bbox_norm": c.get("bbox")}, text=False)}
                      for c in f.get("callouts") or []],
           "source": v.src((e.get("sources") or [None])[0], text=False)}
    if f.get("keynotes"):
        out["keynotes"] = f["keynotes"]
    if f.get("referenced_from"):
        out["referenced_from"] = f["referenced_from"]
    if f.get("codes_named"):
        out["codes_named"] = f["codes_named"]
    if f.get("callouts_total", 0) > len(f.get("callouts") or []):
        out["more_callouts"] = f["callouts_total"] - len(f.get("callouts") or [])
    return out


_POINTER = re.compile(r"^\s*(?:SEE|REFER(?:\s+TO)?|REF\.?|PER)\b|\b(?:SEE|REFER\s+TO)\s+(?:DETAIL|DTL|SHEET|SECTION|\d{1,2}\s*/|"
                      r"[A-Z]{1,2}-?\d)", re.I)
_DEFINING_TITLE = re.compile(r"\bASSEMBL(?:Y|IES)\b|\bTYPES?\b|\b(?:WALL|ROOF|FLOOR|BUILDING)\s+SECTIONS?\b|\bTYPICAL\b|"
                             r"\bCONSTRUCTION\b", re.I)


def assembly_facts(project_id: str, query: str, *, project_dir: Path | None = None) -> dict:
    """The printed assemblies a construction question names (see the module doc)."""
    from . import answers
    v = answers._View(answers._record(project_id, project_dir))
    q = " ".join(str(query or "").split())
    kinds = asked_kinds(q)
    ref = _ref(q)
    pool = [e for e in v.E.values() if e["kind"] in ("assembly", "detail")]
    words, _ = ask_words(q, extra_stop={"WALL", "WALLS", "ROOF", "ROOFS", "CANOPY", "CANOPIES", "FLOOR", "CEILING",
                                         "FOUNDATION", "FOOTING", "PARAPET", "SOFFIT", "AT", "THE", "OF", "ON", "IN",
                                         "MADE", "BUILT", "CONSTRUCTED", "CONSIST", "DETAIL", "SECTION", "ASSEMBLY"})
    words = [w for w in words if not re.fullmatch(r"[A-Z]?\d+[A-Z]?|[A-Z]{1,3}\d", w)]
    picked = []
    if ref:
        n, sheet = ref
        picked = [e for e in pool if canonical(e["facts"].get("detail")) == n and canonical(e["facts"].get("sheet_number")) == sheet]
    if not picked:
        cands = []
        for e in pool:
            f = e["facts"]
            ek = f.get("assembly_kinds") or []
            if kinds and not set(kinds) & set(ek):
                continue
            if not kinds and e["kind"] != "assembly" and not (set(words) & set(_words(f.get("title")))):
                continue        # no construction named: an assembly, or any detail its title words name
            title = set(_words(f.get("title")))
            calls = f.get("callouts") or []
            # a callout that only points elsewhere ("MEMBRANE ROOFING, SEE 3/A-501") prints no layer: the view it points
            # at defines the construction, this one references it
            own = [c for c in calls if not _POINTER.search(str(c.get("text") or ""))]
            body = set(w for c in own for w in _words(c.get("text")))
            pointed = set(w for c in calls if c not in own for w in _words(c.get("text")))
            score = sum(3 for w in words if w in title) + sum(1 for w in words if w in body and w not in title)
            # a wall section ranks before a detail that only touches a wall (a jamb, a lintel); the defining view (its
            # title names the construction as an assembly / type / section, its own callouts print the layers) first
            prime = 1 if ek and kinds and ek[0] in kinds else 0
            if prime and len(own) >= 3 and _DEFINING_TITLE.search(str(f.get("title") or "")):
                prime = 2
            if words and not any(w in body or w in title for w in words) and any(w in pointed for w in words):
                prime = -1      # names the asked words only in pointers to another view
            cands.append((score, prime, e))
        if words and any(s for s, _, _ in cands):
            top = max(s for s, _, _ in cands)
            cands = [c for c in cands if c[0] >= max(1, top - 1)]
        cands.sort(key=lambda c: (-c[0], -c[1], -len(c[2]["facts"].get("callouts") or []),
                                  str(c[2]["facts"].get("sheet_number")), str(c[2]["facts"].get("detail"))))
        picked = [c[2] for c in cands]
    shown = [_assembly_view(v, e) for e in picked[:MAX_ASSEMBLIES]]
    # the construction's words printed anywhere else (a general note "ALL EXTERIOR WALLS ...", a wall type legend)
    kw = [stem(k) for k in kinds if k not in ("section", "stair")]
    printed = []
    if kw:
        for k in kw[:1]:
            printed = [m for m in mentions(v, [k] + words[:2], kinds=("note", "keynote", "legend", "schedule_row", "scope_key"),
                                           limit=10)
                       if _CONSTRUCTION.search(m["text"]) or len(m["text"].split()) >= 4] if words else \
                [m for m in mentions(v, [k], kinds=("note", "keynote", "legend"), limit=40)
                 if re.search(r"\b(?:CONSTRUCTION|ASSEMBLY|ASSEMBLIES|TYPE|SHALL|INSULAT|SHEATHING|MEMBRANE|VENEER|STUD|CMU|"
                              r"GYPSUM|BOARD|PANEL)", m["text"], re.I)][:10]
    if not shown and not printed:
        what = " / ".join(kinds) if kinds else "that construction"
        out = {**answers._not_in_record(f"No titled section or detail of the {what} matching", q, _ASSEMBLY_COVERAGE),
               "looked_in": _ASSEMBLY_COVERAGE, "assemblies_in_record": sum(1 for e in pool if e["kind"] == "assembly"),
               "suggestions": [e["label"] for e in pool if e["kind"] == "assembly"][:8], **answers._state(v)}
        return out
    out = {"status": "ok", "query": q, "kinds": kinds, "assemblies": shown, "printed_mentions": printed,
           "looked_in": _ASSEMBLY_COVERAGE,
           "sources": [a["source"] for a in shown if a.get("source")] + [s for m in printed for s in m["sources"][:1]],
           **answers._state(v)}
    if len(picked) > MAX_ASSEMBLIES:
        out["more"] = [{"ref": e["facts"].get("ref"), "title": e["facts"].get("title")} for e in picked[MAX_ASSEMBLIES:30]]
    if not shown:
        out["say"] = "No titled section or detail of it is in the record; these printed notes and entries name it."
    return out
