"""The specifications part: one `spec:<section>` entity per section number, from two sources —

    book            the stored specification generations (backend/specifications/), never re-parsed
    drawing sheet   sections printed on drawing sheets (spec_sheets.py over the plan index's pages; College G-201..G-207)

— with the products named in its clauses (basis of design, manufacturers, the code a product is for), the codes its
clauses print ("1. ACP System (ACT-1):", "2.1 CPTT-1 CARPET TILE"), the hardware sets 08 71 00 lists, and its
outline (parts and articles).

`spec_facts(project_id, query)` is the composite answer for specification questions: by section number, title words,
product, code or topic, the section(s) with the relevant clauses quoted with their sources, the products, the linked
plan entities (codes, schedule rows, sheets, keynotes, hardware sets) and the conflicts. `coverage()` / `coverage_line()`
state where the specifications are (a project manual, drawing sheets, or none) so nothing reads "no spec book" as "no
specifications".
"""
from __future__ import annotations

import re
from collections import defaultdict
from pathlib import Path

from . import inputs
from .schema import canonical

_PRODUCT = re.compile(r"\b(?:BASIS[- ]OF[- ]DESIGN(?:\s+PRODUCTS?)?|MANUFACTURERS?|PRODUCTS?)\s*:\s*(.+)", re.I)
_CODE_TOKEN = re.compile(r"(?<![A-Z0-9-])([A-Z]{1,5}-?\d{1,3}[A-Z]?)(?![A-Z0-9]|-\d|/\d)")   # not a model no. "P1-500"
_HCODE = re.compile(r"(?<![A-Z0-9-])([A-Z]{2,5}-\d{1,3}[A-Z]?)(?![A-Z0-9]|-\d|/\d)")
_HW_SET = re.compile(r"\b(?:HARDWARE\s+)?(?:SET|GROUP|HW|HDW)\s*(?:NO\.?|#)?\s*([A-Z]?\d{1,3}[A-Z]?)\b", re.I)
# "Basis-of-Design Product: …", "Basis of Design: …", "BOD: …"
_BOD = re.compile(r"(?:^|[;:]\s*)(?:BASIS[- ]OF[- ]DESIGN|B\.?O\.?D\.?(?=\s*[:\-–]))(?:\s+PRODUCTS?|\s+MANUFACTURERS?)?\s*[:.\-–]?\s*(.*)", re.I)
_MFR_HEAD = re.compile(r"\bMANUFACTURERS?\s*:|\bONE OF THE FOLLOWING\s*:?\s*$|\bAVAILABLE PRODUCTS\b|"
                       r"\bBASIS[- ]OF[- ]DESIGN PRODUCTS?\s*:", re.I)
_BY = re.compile(r"^(.*?),?\s+(?:as\s+)?(?:manufactured\s+)?by\s+([A-Z][A-Za-z&.'’-]*(?:\s+[A-Z&][A-Za-z&.'’-]*){0,4})\.?$")
# a listed maker marked as the basis of design: "(Basis of Design)", "(BOD)", "- Basis of Design Product"
_BOD_MARK = re.compile(r"\(\s*(?:basis[- ]of[- ]design|B\.?O\.?D\.?)(?:\s+products?)?\s*\)"
                       r"|\s[-–—,]\s*basis[- ]of[- ]design(?:\s+products?)?\s*\.?\s*$", re.I)
_OR_EQUAL = re.compile(r"\bor\s+(?:approved\s+)?equal\b|\bequivalent\b|\bsubstitutions?\b", re.I)
_MARKER = re.compile(r"^\s*(?:\d{1,2}\.\d{1,2}|[A-Za-z0-9]{1,2}[.)]|\([A-Za-z0-9]{1,2}\))\s+")
_ARTICLE_HEAD = re.compile(r"^\s*\d{1,2}\.\d{1,2}\s+[A-Z][A-Z0-9 ,&/'()-]{2,}$")
_GENERIC_PRODUCT = re.compile(r"^\s*(?:subject to compliance|provide|comply|as indicated|see\b|specifications?\s*:|a specification\b)", re.I)
_STANDARDS = re.compile(r"\b(?:ASTM|ANSI|NFPA|UL|ISO|ACI|AISC|AWS|ASME|ASHRAE|IEEE|AWWA|CISCA|BHMA|SDI|NEMA)\s*$")

SOURCE_BOOK, SOURCE_SHEET = "book", "drawing sheet"
MAX_PRODUCTS = 40


def _tree(clauses):
    by_id = {c["id"]: c for c in clauses}
    kids = defaultdict(list)
    for c in clauses:
        if c.get("parent") in by_id:
            kids[c["parent"]].append(c["id"])
    return by_id, kids


def _ancestors(c, by_id, n=4):
    out, seen = [], {c["id"]}
    p = by_id.get(c.get("parent"))
    while p is not None and len(out) < n and p["id"] not in seen:
        out.append(p)
        seen.add(p["id"])
        p = by_id.get(p.get("parent"))
    return out


def with_children(c, by_id, kids, limit=600) -> str:
    """The clause's text followed by its sub-items ("1. ACP System (ACT-1): a. Basis of Design: Ultima. b. ...")."""
    text = c["text"]
    stack = list(reversed(kids.get(c["id"], [])))
    while stack and len(text) < limit:
        k = by_id[stack.pop()]
        text += " " + k["text"]
        stack.extend(reversed(kids.get(k["id"], [])))
    return text[:limit]


def codes_in(text: str) -> list[str]:
    """Codes a clause prints (RT-1, S3, TPV-1), never a standard's number ("ASTM F150", "UL 10C")."""
    up = str(text or "").upper()
    return sorted({canonical(m.group(1)) for m in _CODE_TOKEN.finditer(up)
                   if re.search(r"\d", m.group(1)) and not _STANDARDS.search(up[max(0, m.start() - 12):m.start()])})


def ordered_products(products: list[dict]) -> list[dict]:
    """The basis of design first, then named products, then the alternates and "or equal" allowances (stable within)."""
    rank = {"basis_of_design": 0, "named": 1, "alternate": 2, "or_equal": 3}
    return sorted(products, key=lambda p: rank.get(p.get("role") or ("basis_of_design" if p.get("basis_of_design") else "named"), 1))


def _box(v) -> bool:
    return isinstance(v, (list, tuple)) and len(v) == 4 and all(isinstance(x, (int, float)) for x in v)


# ── sections printed on drawing sheets ──────────────────────────────────────


def spec_sheet_keys(parts_or_record: dict) -> set:
    plans = (parts_or_record.get("parts") or parts_or_record).get("plans") or {}
    return {row["sheet"] for row in (plans.get("sheet_specs") or {}).get("sheets") or []}


# ── coverage ────────────────────────────────────────────────────────────────


def sheet_label(key: str, numbers: dict) -> str:
    """A sheet's printed number, or "<file> p.<n>" for a page that prints none (a project manual bound into the set)."""
    if numbers.get(key):
        return numbers[key]
    name, _, page = str(key).partition("#")
    return f"{name} p.{page or 1}"


def sheet_list(keys, numbers: dict, limit: int = 14) -> str:
    """Sheets as a person reads them: numbered sheets by number ("G-201, G-202, …"), unnumbered pages of one file as
    page ranges ("dwg-police.pdf pages 1–11, 49–114"). Never the first and last of a non-contiguous run alone."""
    keys = list(dict.fromkeys(k for k in keys or [] if k))
    named = [numbers[k] for k in keys if numbers.get(k)]
    pages: dict[str, list[int]] = {}
    for k in keys:
        if not numbers.get(k):
            name, _, p = str(k).partition("#")
            pages.setdefault(name, []).append(int(p) if p.isdigit() else 1)
    bits = []
    if named:
        bits.append(", ".join(named[:limit]) + (f" and {len(named) - limit} more" if len(named) > limit else ""))
    for name, nums in pages.items():
        nums = sorted(set(nums))
        runs, start = [], nums[0]
        for a, b in zip(nums, nums[1:] + [None]):
            if b != a + 1:
                runs.append(f"{start}–{a}" if a != start else f"{a}")
                start = b
        bits.append(f"{name} page{'s' if len(nums) > 1 else ''} " + ", ".join(runs))
    return "; ".join(bits)


_SPEC_TITLE = re.compile(r"SPECIFICATION|PROJECT\s+MANUAL", re.I)


def coverage(record: dict) -> dict:
    """Where the record's specifications come from: {state: book | drawing_sheets | book+drawing_sheets | pending |
    none, books, drawing_sheets, spec_note_sheets, sections, line}."""
    parts = record.get("parts") or {}
    specs = parts.get("specs") or {}
    plans = parts.get("plans") or {}
    E = record.get("entities") or {}
    sheet_specs = plans.get("sheet_specs") or {}
    from .inventory import number_of
    numbers = {k[6:]: number_of(e["facts"]) for k, e in E.items() if e.get("kind") == "sheet"}
    books = [{"name": b["name"], "sections": len({s.get("number") for s in b.get("sections") or []}),
              "complete": bool(b.get("source_read_complete"))} for b in (specs.get("index") or {}).get("books") or []]
    pending = (specs.get("index") or {}).get("pending") or []
    for r in sheet_specs.get("sheets") or []:
        if r.get("number") and not numbers.get(r["sheet"]):
            numbers[r["sheet"]] = r["number"]
    books = [b for b in books if not b.get("name", "").endswith("(drawing sheets)")]
    sheet_rows = sheet_specs.get("sheets") or []
    on_sheets = sorted({s["number"] for s in sheet_specs.get("sections") or []})
    sheet_keys = [r["sheet"] for r in sheet_rows]
    sheet_nums = [sheet_label(k, numbers) for k in sheet_keys]
    titles = {}
    for s in sheet_specs.get("sections") or []:
        titles.setdefault(s["number"], s.get("title") or "")
    # sheets whose notes are headed as specifications ("PLUMBING GENERAL NOTES AND SPECIFICATIONS", a "SPECIFICATIONS"
    # block of notes): specification text on the drawings, named as notes, never as sections
    notes = list(dict.fromkeys(sheet_label(n["sheet"], numbers) for n in sheet_specs.get("spec_note_sheets") or []
                               if n["sheet"] not in sheet_keys))
    # sheets the set titles as specifications whose text was not read as sections (raster text, notes-style specs):
    # they are where the specifications are, and are named as such, never dropped
    titled = [k[6:] for k, e in E.items() if e.get("kind") == "sheet" and not (e.get("facts") or {}).get("superseded_by")
              and _SPEC_TITLE.search(str((e.get("facts") or {}).get("title") or "")) and k[6:] not in sheet_keys]
    titled_labels = [sheet_label(k, numbers) for k in titled]
    sections = sum(1 for e in E.values() if e.get("kind") == "spec")
    state = "+".join(x for x in ("book" if books else "", "drawing_sheets" if on_sheets else "") if x) or (
        "pending" if pending else "titled_sheets" if titled else "none")
    bits = []
    if books:
        bits.append("project manual " + "; ".join(f"{b['name']} ({b['sections']} sections)" for b in books[:3]))
    if on_sheets:
        listed = "; ".join(f"{n} {titles.get(n) or ''}".strip() for n in on_sheets[:24]) + (
            f"; and {len(on_sheets) - 24} more" if len(on_sheets) > 24 else "")
        bits.append(f"printed on drawing sheets {sheet_list(sheet_keys, numbers)} ({len(on_sheets)} sections: {listed}"
                    + ("; no separate project manual)" if not books and not pending else ")"))
    if pending:
        bits.append("not indexed yet: " + ", ".join(str(p.get("name")) for p in pending[:3]))
    if titled:
        bits.append(f"sheets titled as specifications whose text is not indexed as sections: {sheet_list(titled, numbers)} "
                    "(read those sheets)")
    if not bits and notes:
        bits.append("no project manual is uploaded and no drawing sheet prints a specification section; the drawings "
                    "print general notes headed as specifications on " + ", ".join(notes[:8]) + " (notes, not sections: "
                    "read them for specification requirements)")
    elif not bits:
        bits.append("none in the set — no project manual is uploaded and no drawing sheet prints a specification section")
    elif notes:
        bits.append("general notes titled specifications on " + ", ".join(notes[:6]) + " (notes, not sections)")
    cited = sorted({n for e in E.values() for n in (e.get("facts") or {}).get("spec_citations_unresolved") or []
                    if re.match(r"^\d", str(n))})
    if cited:
        bits.append(f"the drawings cite {len(cited)} section number(s) not in the record ("
                    + ", ".join(cited[:5]) + (", …" if len(cited) > 5 else "") + ")")
    line = ("SPECIFICATIONS: " + "; ".join(bits) + "."
            + (" spec_facts answers specification questions (section, product, code or topic) from these." if sections else ""))
    return {"state": state, "books": books, "pending": [p.get("name") for p in pending],
            "drawing_sheets": {"sheets": sheet_nums, "sections": on_sheets, "pages": sheet_list(sheet_keys, numbers),
                               "by_section": [{"section": f"{n} {titles.get(n) or ''}".strip(),
                                               "sheets": sheet_list([r["sheet"] for r in sheet_rows if n in (r.get("sections") or [])], numbers),
                                               "sheet_ids": [r["sheet"] for r in sheet_rows if n in (r.get("sections") or [])][:20]}
                                              for n in on_sheets][:80]} if on_sheets else None,
            "titled_sheets": titled_labels, "spec_note_sheets": notes, "sections": sections, "cited_not_in_record": cited[:20], "line": line}


def coverage_line(project_dir: Path) -> str:
    """The project block's one specification line, from the stored record (no rebuild). Never raises."""
    try:
        from . import storage
        record = storage.load(Path(project_dir))
        if not record or not record.get("entities"):
            return ""
        return "\n" + coverage(record)["line"]
    except Exception:   # noqa: BLE001 - the block keeps its other lines; spec_facts says why
        import logging
        logging.getLogger("spline.project_record").warning("spec coverage line failed for %s", project_dir, exc_info=True)
        return ""


# ── spec_facts ──────────────────────────────────────────────────────────────

_Q_STOP = {"WHAT", "WHATS", "WHICH", "THE", "SPEC", "SPECS", "SPECIFICATION", "SPECIFICATIONS", "SPECIFIED", "SECTION",
           "SECTIONS", "SAY", "SAYS", "ABOUT", "DOES", "DO", "FOR", "AND", "ANY", "THERE", "THIS", "THAT", "PROJECT",
           "MANUAL", "BOOK", "PRODUCT", "PRODUCTS", "REQUIRED", "REQUIREMENTS", "USED", "USE", "GOES", "GO", "TELL",
           "SHOW", "WITH", "ARE", "IS", "WHERE", "HOW", "MADE", "FROM", "DIVISION", "DIV", "PART", "INCLUDED", "BOUND",
           "SET", "PLANS", "DRAWINGS", "ITS", "HAVE", "HAS", "OUR", "THEY", "THEM", "CAN", "YOU", "ME", "WE", "ALL",
           "TYPE", "TYPES", "KIND", "GET", "GIVE", "LIST", "WANT", "NEED", "PLEASE", "INTERIOR", "EXTERIOR", "GENERAL",
           "LOCATION", "LOCATIONS", "REQUIRE", "REQUIRES", "SPECIFY", "SPECIFIES", "CALL", "CALLS", "NEEDED", "STATE"}
_GENERIC_TITLE = {"AND", "THE", "OF", "FOR", "SYSTEMS", "SYSTEM", "ACCESSORIES", "GENERAL", "PRODUCTS", "MATERIALS",
                  "WORK", "REQUIREMENTS", "PROCEDURES", "INTERIOR", "EXTERIOR"}
# topic words → the MasterFormat groups that would specify them (so "is there a flooring section?" can answer with
# what IS bound in that division instead of an empty search)
_TOPIC_GROUPS = [
    (re.compile(r"^(?:FLOOR|LVT|VCT|VINYL|RESILIENT|LINOLEUM|RUBBER)"), ("09 6",)),
    (re.compile(r"^(?:CARPET)"), ("09 68",)), (re.compile(r"^(?:TILE|PORCELAIN|CERAMIC)"), ("09 3", "09 6")),
    (re.compile(r"^(?:CEIL|ACOUST|ACT$)"), ("09 5",)), (re.compile(r"^(?:PAINT|COATING|SEALER|STAIN)"), ("09 9",)),
    (re.compile(r"^(?:BASE)"), ("09 65",)), (re.compile(r"^(?:GYPSUM|DRYWALL|STUD|FRAMING)"), ("09 2",)),
    (re.compile(r"^(?:DOOR|FRAME)"), ("08 1", "08 3")), (re.compile(r"^(?:HARDWARE|LOCK|HINGE|CLOSER)"), ("08 71",)),
    (re.compile(r"^(?:GLAZ|GLASS|WINDOW|STOREFRONT)"), ("08 4", "08 5", "08 8")), (re.compile(r"^(?:CONCRETE)"), ("03",)),
    (re.compile(r"^(?:PLUMB|FIXTURE|LAVATOR|TOILET|WATER)"), ("22", "10 2")), (re.compile(r"^(?:PARTITION|COMPARTMENT)"), ("10 21",)),
    (re.compile(r"^(?:ELECTRIC|LIGHT|RECEPTACLE|WIRING)"), ("26",)), (re.compile(r"^(?:HVAC|DUCT|MECHANICAL)"), ("23",)),
    (re.compile(r"^(?:ROOF)"), ("07 3", "07 4", "07 5")), (re.compile(r"^(?:INSULAT)"), ("07 2",)),
    (re.compile(r"^(?:SEALANT|CAULK)"), ("07 92",)), (re.compile(r"^(?:SUBSTITUT|SUBMITTAL|CLOSEOUT|WARRANT)"), ("01",)),
]


def stem(word: str) -> str:
    """PAINTING, PAINTS → PAINT; CEILINGS → CEIL; FIXTURES → FIXTURE; ACCESSORIES → ACCESSORY; BOXES → BOX."""
    w = word.upper()
    for suf in ("INGS", "ING", "IES"):
        if len(w) - len(suf) >= 4 and w.endswith(suf):
            return w[: -len(suf)] + ("Y" if suf == "IES" else "")
    if len(w) >= 6 and w.endswith(("SSES", "XES", "CHES", "SHES", "ZES")):
        return w[:-2]
    if len(w) >= 5 and w.endswith("S") and not w.endswith(("SS", "US", "IS")):
        return w[:-1]
    return w


def _words(text) -> list[str]:
    return re.findall(r"[A-Z][A-Z0-9]+", str(text or "").upper())


def _stems(text, stop=()) -> set[str]:
    return {stem(w) for w in _words(text) if len(w) >= 3 and w not in stop}


def _hw_terms(query: str) -> list[str]:
    from .plans import hw_key
    return [hw_key(m.group(1)) for m in re.finditer(r"\b(?:HARDWARE|HDWR?|HW)\s*(?:SET|GROUP)?\s*(?:NO\.?|#)?\s*([A-Z]?\d{1,3}(?:\.\d{1,2})?[A-Z]?)\b",
                                                   str(query or "").upper())]


def _query_terms(query: str):
    from reading.source_links import spec_number
    q = str(query or "")
    numbers = []
    for m in re.finditer(r"(?<!\d)(\d{2})[\s-]?(\d{2})[\s-]?(\d{2})(?:\.(\d{2}))?(?!\d)", q):
        n = spec_number("".join(m.group(i) or "" for i in (1, 2, 3)) + (f".{m.group(4)}" if m.group(4) else ""))
        if n:
            numbers.append(n)
    codes = [canonical(t) for t in re.findall(r"(?<![A-Za-z0-9-])([A-Za-z]{1,5}-?\d{1,3}[A-Za-z]?)(?![A-Za-z0-9])", q)
             if re.search(r"[A-Za-z]", t) and re.search(r"\d", t)]
    words = [w for w in _words(re.sub(r"(?<!\d)\d{2}[\s-]?\d{2}[\s-]?\d{2}", " ", q)) if len(w) >= 3 and w not in _Q_STOP
             and canonical(w) not in codes]
    return numbers, codes, words


# the trade abbreviations a question uses for what a section title spells out
_ABBREVIATIONS = {"LVT": ("LUXURY", "VINYL", "RESILIENT"), "LVP": ("LUXURY", "VINYL", "RESILIENT"),
                  "VCT": ("VINYL", "COMPOSITION", "RESILIENT"), "ACT": ("ACOUSTICAL", "CEILING"), "ACP": ("ACOUSTICAL", "PANEL"),
                  "CPT": ("CARPET",), "GWB": ("GYPSUM", "BOARD"), "HM": ("HOLLOW", "METAL"), "FRP": ("REINFORCED", "PANEL"),
                  "RTU": ("ROOFTOP",), "VWC": ("WALL", "COVERING"), "EWC": ("WATER", "COOLER")}


_BOOK_CACHE: dict = {}


def _book_clauses(project_dir: Path, record: dict) -> dict:
    """{section number: [clause rows]} of the current books, read from the stored generations (cached per generation)."""
    gens = tuple(sorted(((record.get("parts") or {}).get("specs") or {}).get("generations", {}).items()))
    key = (str(project_dir), gens)
    if key in _BOOK_CACHE:
        return _BOOK_CACHE[key]
    from reading.source_links import spec_number
    out = defaultdict(list)
    try:
        books, _, _ = inputs.spec_books(Path(project_dir), inputs.project(Path(project_dir)))
    except Exception:   # noqa: BLE001 - stated as partial by the caller
        books = None
    for book in books or []:
        number_of = {s["section_id"]: spec_number(s.get("number") or "") for s in book["sections"]}
        for c in book["clauses"]:
            n = number_of.get(c.get("section_id"))
            if n:
                out[n].append({**c, "sheet": f"{book['name']}#{c['page']}" if c.get("page") else book["name"],
                               "book": book["name"], "source_sha256": book["source_sha256"]})
    if books is None:
        return {"__unreadable__": True}
    if len(_BOOK_CACHE) > 6:
        _BOOK_CACHE.pop(next(iter(_BOOK_CACHE)))
    _BOOK_CACHE[key] = dict(out)
    return _BOOK_CACHE[key]


def _clauses_for(number: str, record: dict, project_dir: Path, books_cache: dict) -> list[dict]:
    sheet_specs = ((record.get("parts") or {}).get("plans") or {}).get("sheet_specs") or {}
    rows = [c for c in sheet_specs.get("clauses") or [] if c["section"] == number]
    # a book's section heading ("SECTION 01 25 00 / SUBSTITUTION PROCEDURES") and page furniture are not clauses
    return rows + [c for c in books_cache.get(number) or [] if c.get("path") and c["path"][0] != "Source furniture"]


MAX_CLAUSES = 10


def _is_article(c) -> bool:
    if c.get("kind"):
        return c["kind"] == "article"
    path = c.get("path") or []
    return (len(path) == 2 and str(path[0]).startswith("PART") and bool(re.match(r"^\d{1,2}\.\d{1,2}$", str(path[1])))
            and str(c.get("text") or "").lstrip().startswith(str(path[1])))     # not "END OF SECTION" under 3.1


def _outline_of(rows):
    """A book section's parts and articles, from its clause paths (a sheet section stores its own outline)."""
    parts = {}
    for c in rows:
        if _is_article(c):
            p = parts.setdefault(str(c["path"][0]), {"part": str(c["path"][0]), "title": "", "articles": []})
            p["articles"].append(" ".join(c["text"].splitlines()[0].split())[:80])     # "2.1 CPTT-1 CARPET TILE"
    return list(parts.values())


def _outline(outline):
    return [{"part": p["part"], "title": p["title"], "articles": p["articles"][:12]} for p in outline][:6]


def _clause_ref(c) -> str:
    path = [p for p in c.get("path") or [] if not str(p).startswith("PART")]
    if not path and c.get("path"):
        return str(c["path"][-1])
    return ".".join(str(p) for p in path)


def _cite(v, c, by_id, kids, *, children=False) -> dict:
    sheet = c.get("sheet") or ""
    out = {"id": c["id"], "ref": _clause_ref(c), "text": with_children(c, by_id, kids, 500) if children else c["text"][:500],
           "quote": c["text"][:300], "sheet": v.number.get(sheet, sheet), "sheet_id": sheet, "page": c.get("page"),
           "bbox": [round(x, 4) for x in c["bbox"]] if _box(c.get("bbox")) else None}
    ctx = [a["text"][:160] for a in _ancestors(c, by_id, 3)]
    if ctx:
        out["context"] = list(reversed(ctx))
    if c.get("book"):
        out["book"] = c["book"]
    return out


# ── requirement statements ───────────────────────────────────────────────────
# A section's requirements as statements: PART 2 (products: type, grade, rating, size, standard, basis of design) and
# PART 3 (application / installation: where, in, below slab, exposed, exterior, minimum sizes), one per printed sentence,
# with the item or location its label names ("Indoors: EMT …", "Receptacles: specification grade, 20 A …"), the numeric
# limits it prints with their units, and a pointer when it sends the reader to the drawings instead of stating a value.
# Never a heading alone. The same reading for book clauses and for sections printed on drawing sheets.

_ART_LINE = re.compile(r"^\s*(\d{1,2}\.\d{1,2})\s+([A-Z][A-Z0-9 ,&/'()\-–.]{1,80})\s*$")
_PART_LINE = re.compile(r"^\s*PART\s+[1-3]\b[^a-z]*$")
_END_LINE = re.compile(r"^\s*END\s+OF\s+(?:SECTION|PART)\b", re.I)
_ITEM_MARK = re.compile(r"^\s*(?:(\d{1,2}|[A-Za-z]{1,2})[.)]|\(([A-Za-z0-9]{1,2})\))\s+")
_SENTENCE = re.compile(r"\.\s+(?=[A-Z(\"“])")
_ABBREV = re.compile(r"(?:\b(?:No|Nos|Inc|Co|Corp|St|Fig|Sec|Mr|Ms|Ltd|approx|e\.g|i\.e|etc|min|max|typ|in|ft|Ref|Vol|Div|Art|Para|U\.S)|(?<![A-Za-z])[A-Za-z])$")
_LABEL = re.compile(r"^([A-Z][A-Za-z0-9 ,/&'’()\-–]{1,70}?)\s*:\s+(\S.*)$")
_UNITS = (r"percent|%|inch(?:es)?|in\.|\"|”|mils?|psi|ksi|psf|pcf|lbs?\.?|pounds?(?:\s+per\s+\w+(?:\s+\w+)?)?|gpm|gpf|gal(?:lons?)?|"
          r"A\b|amps?|V\b|volts?|AWG|kcmil|feet|foot|ft\.?|'|degrees?\s*[FC]?|°\s?[FC]?|oz|ounces?|gauge|gage|ga\.?|mm|cm|m\b|"
          r"kg(?:/m3)?|ohms?|RH|hours?|hrs?|minutes?|days?|years?|kV|kVA|kW|Hz|STC|NRC|CAC|lux|fc|footcandles?|cfm|fpm|"
          r"lb/cu\.?\s*yd\.?|pounds\s+per\s+cubic\s+yard|cubic\s+yards?|sq\.?\s*ft\.?|square\s+feet|SF|LF|BTUH?")
_VALUE = re.compile(r"(?<![\w.])(?:#\s?\d{1,2}\s*AWG|\d+(?:[.,]\d+)?(?:\s*(?:to|-|–|and)\s*\d+(?:\.\d+)?)?(?:\s+\d/\d+)?\s*(?:"
                    + _UNITS + r")(?![A-Za-z])|\d+/\d+\s*(?:inch(?:es)?|in\.|\"|”)|0?\.\d{2,4}(?:\s*(?:inch|in\.|\"|”))?|"
                    r"NEMA\s+\d{1,2}-\d{1,3}[A-Z]{0,2}|\bGrade\s+\d{1,3}\b|\bClass\s+[A-Z0-9]{1,3}\b|\bType\s+[A-Z0-9/\-]{2,12}\b|"
                    r"\bSchedule\s+\d{2,3}\b|\b\d+\s*-\s*hour\b|(?:\d+(?:\.\d+)?\s*x\s*10\^?-?\d+))", re.I)
_STANDARD = re.compile(r"\b(?:ASTM|ANSI|NFPA|UL|ISO|ACI|AISC|AWS|ASME|ASHRAE|IEEE|AWWA|BHMA|SDI|NEMA|ASSE|CSA|FM|TCNA|ANSI/\w+)\s*[A-Z]?\s?\d[\w.\-/]*", re.I)
_POINTER = re.compile(r"\b(?:as\s+)?(?:indicated|shown|scheduled|noted|detailed|located|specified|called\s+out)\s+(?:on|in)\s+(?:the\s+)?"
                      r"(?:[\w-]+\s+){0,3}?(?:drawings?|plans?|schedules?|details?)\b|\b(?:per|see|refer\s+to|in\s+accordance\s+with)\s+(?:the\s+)?"
                      r"(?:[\w-]+\s+){0,3}?(?:drawings?|plans?|schedules?)\b|\b(?:on|per)\s+Drawings?\s+[A-Z]{0,2}-?\d[\w.]*", re.I)
# a statement's condition: the location / use / application it is printed for
_CONDITION = re.compile(r"\b(?:where|when|if|unless|except)\b[^.;:]{3,80}|\b(?:for|at|in|on|below|under|above|within|behind)\s+"
                        r"(?:the\s+)?(?:[\w-]+\s+){0,4}?(?:floors?|slabs?|walls?|ceilings?|locations?|areas?|rooms?|spaces?|earth|grade|"
                        r"backing|exteriors?|interiors?|exposures?|footings?|foundations?|columns?|beams?|decks?|roofs?|corridors?|"
                        r"finish(?:es)?|surfaces?|applications?|branch\s+circuits?|feeders?|runs?|partitions?)\b", re.I)
_LOCATION_LABEL = re.compile(r"\b(?:indoors?|outdoors?|interior|exterior|exposed|concealed|below|above|under|in\s+earth|underground|"
                             r"wet|damp|dry|slab|grade|earth|ceilings?|walls?|floors?|roofs?|locations?|areas?|spaces?|rooms?|where|"
                             r"at|for|within|behind)\b", re.I)
_REQ_STOP = {"LOCATION", "LOCATIONS", "REQUIRE", "REQUIRED", "REQUIREMENT", "REQUIREMENTS", "SPECIFY", "SPECIFIED", "CALL",
             "CALLED", "NEED", "NEEDED", "ALLOWED", "PERMITTED", "STATE", "STATED", "WHAT", "WHICH"}
MAX_REQUIREMENTS = 24
# words that name a property asked about, never the item ("Standards: No 87 …" is no answer to "the reinforcing standard")
_ATTRIBUTE_STEMS = {"STANDARD", "GRADE", "TYPE", "SIZE", "COLOR", "COLOUR", "FINISH", "MATERIAL", "RATING", "CLASS",
                    "THICKNES", "THICKNESS", "GAUGE", "MODEL", "STYLE", "WARRANTY", "SUBMITTAL", "PRODUCT", "MANUFACTURER",
                    "REQUIREMENT", "MINIMUM", "MAXIMUM", "CONTENT", "RATIO", "STRENGTH", "DIMENSION", "SPACING"}


def _body_lines(c) -> tuple[str, list[str]]:
    """(article heading printed in the clause, the clause's body lines): "PART 2 - PRODUCTS / 2.1 DEVICES" heads a book
    clause; the body is what is left (a heading alone has none)."""
    head, body = "", []
    for ln in str(c.get("text") or "").splitlines() or [""]:
        if _PART_LINE.match(ln) or _END_LINE.match(ln):
            continue
        m = _ART_LINE.match(ln)
        if m and not body:
            head = f"{m.group(1)} {' '.join(m.group(2).split())}"
            continue
        body.append(ln.strip())
    text = ""
    for ln in body:
        if not ln:
            continue
        text = (text[:-1] + ln) if text.endswith("-") and ln[:1].islower() else (f"{text} {ln}" if text else ln)
    return head, ([text] if text else [])


def sentences(text: str) -> list[str]:
    """A clause's sentences: split at ". " before a capital, never after an abbreviation ("No. 4", "Inc.") or a letter."""
    out, start = [], 0
    for m in _SENTENCE.finditer(text):
        if _ABBREV.search(text[start:m.start()]):
            continue
        out.append(text[start:m.start() + 1].strip())
        start = m.end()
    out.append(text[start:].strip())
    return [x for x in out if x]


def _label(text: str) -> tuple[str, str]:
    """(label, rest) of "Label: rest"; a clause that is only a label ("Normal Weight Concrete:") has no rest."""
    m = _LABEL.match(text) or re.match(r"^([A-Z][A-Za-z0-9 ,/&'’()\-–]{1,90}?)\s*:\s*$", text)
    if m and len(m.group(1).split()) <= 9 and not re.search(r"\d{3,}", m.group(1)):
        return " ".join(m.group(1).split()), (m.group(2).strip() if m.lastindex and m.lastindex >= 2 else "")
    return "", text


def _values(text: str) -> list[str]:
    out = []
    for m in _VALUE.finditer(text):
        v = " ".join(m.group(0).split()).strip(" ,;")
        if v and v not in out and not re.fullmatch(r"\d{4}", v):
            out.append(v)
    for m in _STANDARD.finditer(text):
        v = " ".join(m.group(0).split())
        if v not in out:
            out.append(v)
    return out[:12]


def requirement_statements(rows, by_id) -> list[dict]:
    """Every requirement statement of a section's clause rows, in printed order (see the note above)."""
    out, article, art_ref = [], "", ""
    for c in rows:
        path = [str(p) for p in c.get("path") or []]
        part = next((p for p in path if p.startswith("PART")), "")
        head, body = _body_lines(c)
        if _is_article(c):
            article = head or " ".join(str(c.get("text") or "").splitlines()[0].split())
            art_ref = path[1] if len(path) > 1 else article.split(" ")[0]
            if not body:
                continue
        elif head:
            article, art_ref = head, head.split(" ")[0]
        if not body:
            continue
        # the article the clause sits in: its own path ("2.1"), else the heading read before it in the section
        own_art = next((p for p in path if re.fullmatch(r"\d{1,2}\.\d{1,2}", p)), "")
        if own_art and own_art != art_ref:
            anc = next((a for a in [c, *_ancestors(c, by_id, 6)] if _is_article(a)), None)
            if anc is not None:
                article, art_ref = " ".join(str(anc["text"]).splitlines()[0].split()), own_art
        ref_parts = [p for p in path if not p.startswith("PART")]
        if art_ref and (not ref_parts or not re.fullmatch(r"\d{1,2}\.\d{1,2}", ref_parts[0])):
            ref_parts = [art_ref] + ref_parts
        ref = ".".join(ref_parts) or art_ref
        mk0 = _ITEM_MARK.match(body[0])
        if mk0 and (mk0.group(1) or mk0.group(2)) and re.fullmatch(r"\d{1,2}\.\d{1,2}", ref or ""):
            ref = f"{ref}.{mk0.group(1) or mk0.group(2)}"      # "2.3 RT-1 RUBBER TILE / A. Basis of design: …" is 2.3.A
        text = _ITEM_MARK.sub("", body[0], count=1)
        # the labels of the items it is listed under ("1. ACP System (ACT-1):" over "a. Basis of Design: …")
        under = [lab for a in reversed(_ancestors(c, by_id, 3)) if not _is_article(a)
                 for lab in [_label(_ITEM_MARK.sub("", _body_lines(a)[1][0] if _body_lines(a)[1] else "", count=1))[0]] if lab]
        clause_label, _ = _label(text)
        sref = ref
        for k, sentence in enumerate(sentences(text)):
            sentence = sentence.strip()
            mk = _ITEM_MARK.match(sentence) if k else None
            if mk and re.fullmatch(r"[A-Z]|\d{1,2}", mk.group(1) or ""):
                # "… core. B. Exterior doors: …": the next paragraph printed in the same clause
                sentence = sentence[mk.end():]
                sref = ".".join([*ref.split(".")[:-1], mk.group(1)]) if "." in ref else mk.group(1)
                clause_label = _label(sentence)[0]
            if not sentence.endswith((".", ":", ";")):
                sentence += "."
            sentence = re.sub(r"(?<!\.)\.\.$", ".", sentence)
            label, rest = _label(sentence)
            if not label and k and clause_label:
                label_ctx = clause_label        # "Receptacles: … . Tamper resistant …" stays about receptacles
            else:
                label_ctx = label
            cond = ""
            if label and _LOCATION_LABEL.search(label):
                cond = label
            m = _CONDITION.search(rest)
            if m:
                cond = (cond + "; " if cond else "") + " ".join(m.group(0).split()).strip(" ,")
            pointer = _POINTER.search(sentence)
            values = _values(rest)
            if label and not rest.strip(" .:;"):
                out.append({"heading_only": True, "label": label, "part": part, "article": article, "under": under,
                            "text": sentence, "ref": sref, "numeric": False, "values": []})
                continue        # "Water:" over its items: a label, no requirement of its own
            out.append({"ref": sref, "article": article, "part": part, "label": label_ctx, "under": under,
                        "text": sentence[:400], "condition": cond[:160], "values": values,
                        "numeric": bool([v for v in values if re.search(r"\d", v)]),
                        **({"pointer": " ".join(pointer.group(0).split())} if pointer else {}),
                        "clause_id": c["id"], "sheet_id": c.get("sheet") or "", "page": c.get("page"),
                        "bbox": [round(x, 4) for x in c["bbox"]] if _box(c.get("bbox")) else None,
                        **({"book": c["book"]} if c.get("book") else {})})
    return out


def requirements_for(rows, by_id, content: set, section_stems: set, *, whole: bool, limit: int = MAX_REQUIREMENTS) -> list[dict]:
    """The section's requirement statements about what was asked: a statement whose label, item, article or words carry
    the asked words (every statement of an article titled with them; every PART 2 / 3 statement of a section that is
    itself the item asked, `whole`). The statements that print the asked detail rank first, weighted by how few of the
    section's statements print each asked word ("air" over "content"), then numeric limits, drawing pointers last;
    when some print the detail, the rest of their articles stay with them and unrelated statements go. Headings never."""
    want = {_key(w) for w in content if w not in _REQ_STOP}
    detail = want - {_key(w) for w in section_stems}      # "ratio", "air", "gauge": what is asked about the item
    stmts = [r for r in requirement_statements(rows, by_id) if not r.get("heading_only")]
    keyed = [(_keys(f"{r['label']} {r['text']}"), _keys(f"{r['article']} {' '.join(r['under'])}"), r) for r in stmts]
    df = {w: sum(1 for own, ctx, _ in keyed if w in own | ctx) for w in detail}
    picked = []
    for i, (own, ctx, r) in enumerate(keyed):
        if r["part"] == "PART 1" and not (want & own):
            continue            # PART 1 (summary, submittals) only where it states the asked words
        score = 3 * len(want & _keys(r["label"])) + 2 * len(want & ctx) + len(want & own)
        if not (score or whole):
            continue
        # a rare asked word counts more; a property word ("content", "ratio") less than the thing it is of ("air")
        weight = sum((0.35 if w in _ATTR_KEYS else 1.0) / df[w] ** 0.5 for w in detail & (own | ctx) if df.get(w))
        picked.append((-round(weight, 3), 0 if r["numeric"] else 1, -score, 1 if r.get("pointer") and not r["numeric"] else 0, i, r))
    best = -min((p[0] for p in picked), default=0)
    if detail and best > 0:
        # the statements that print the asked detail best, and the rest of the articles they are printed in ("Copper,
        # Type THHN/THWN-2" beside "Minimum branch circuit size #12 AWG" under 2.1 CONDUCTORS); drawing pointers kept
        top = [p for p in picked if -p[0] >= 0.5 * best]
        arts = {(p[5]["article"], tuple(p[5]["under"][:1])) for p in top}
        # each asked thing keeps its own article ("toilet partition hardware and pilaster shoes": 2.4 HARDWARE AND
        # ACCESSORIES with its hinges and latch, beside 2.3.B Pilaster Shoes): a word no kept statement is headed by
        # brings the statements headed by it (their label, article or parent item)
        head = lambda r: _keys(f"{r['label']} {r['article']} {' '.join(r['under'])}")
        covered = set().union(*(head(p[5]) for p in top)) if top else set()
        uncovered = {w for w in detail - covered if w not in _ATTR_KEYS}
        topic = [p for p in picked if p not in top and uncovered & head(p[5])]
        top = top + topic
        arts |= {(p[5]["article"], tuple(p[5]["under"][:1])) for p in topic}
        picked = top + [p for p in picked if p not in top and ((p[5]["article"], tuple(p[5]["under"][:1])) in arts
                                                               or p[5].get("pointer"))]
    picked.sort(key=lambda t: t[:5])
    return [p[5] for p in picked[:limit]]


_ATTR_KEYS = {s[:6] for s in _ATTRIBUTE_STEMS}
# words a question and a clause spell differently: "w/c" is the water-cement(itious) ratio
_SPELLED = [(re.compile(r"\bw\s?/\s?c(?:m)?\b", re.I), " water cement ratio "),
            (re.compile(r"\bf\s?['’]\s?c\b", re.I), " compressive strength "),
            (re.compile(r"\bga\.?(?=\s|$)|\bgage\b", re.I), " gauge "),
            (re.compile(r"\bmin\.(?=\s)", re.I), " minimum "), (re.compile(r"\bmax\.(?=\s)", re.I), " maximum ")]


def _key(word: str) -> str:
    """A word as compared between a question and a clause: its stem's first six letters (CEMENTITIOUS ~ CEMENT)."""
    return stem(word)[:6]


def _keys(text) -> set:
    t = str(text or "")
    for rx, rep in _SPELLED:
        t = rx.sub(rep, t)
    return {_key(w) for w in _words(t) if len(w) >= 3}


def _source_word(e, v) -> str:
    f = e["facts"]
    bits = []
    if SOURCE_SHEET in f.get("source", ""):
        keys = [k for k in e.get("sheet_ids") or [] if f"sheet:{k}" in v.E]
        numbers = {k: n for k, n in v.number.items() if n != k}
        bits.append("drawing sheet " + (sheet_list(keys, numbers, limit=8) if keys else ", ".join(f.get("sheets") or [])[:80]))
    if f.get("books"):
        bits.append("book " + ", ".join(f["books"])[:80])
    return " + ".join(bits) or f.get("source") or ""


_WHERE = re.compile(r"\b(?:which|what|where|list|show)\b[^?]{0,50}\b(?:sheets?|pages?|drawings?)\b|\bwhere\s+(?:are|is|do|can|would)\b"
                    r"|\b(?:list|what|which)\b[^?]{0,30}\b(?:spec(?:ification)?\s+)?sections\b|\bis\s+there\s+a\s+(?:spec|project\s+manual)"
                    r"|\bdo\s+(?:we|you|i)\s+have\s+(?:the\s+)?(?:specs?|specifications|a\s+project\s+manual)\b", re.I)
_WHERE_STOP = {"SHEET", "SHEETS", "PAGE", "PAGES", "DRAWING", "DRAWINGS", "PRINTED", "PRINT", "FIND", "LOCATED", "LOCATION",
               "CONTAIN", "CONTAINS", "CARRY", "CARRIES", "INCLUDE", "INCLUDES", "SHOWN", "LISTED", "AVAILABLE", "INDEXED",
               "LOADED", "UPLOADED", "COVERED", "COVER", "COVERS", "WHO", "THESE", "WHICH", "ANY", "EXIST", "BOOK", "ONES",
               "SECTIONS", "SECTION", "HAVE", "THERE", "ARE", "SPECS", "SPEC", "SPECIFICATIONS", "SPECIFICATION", "MANUAL",
               "PROJECT", "LIST", "SHOW", "WHERE", "WHAT", "THE", "ALL", "SET", "PLANS", "WITH", "HAS", "INCLUDED", "PRINTS"}


def where_asked(query: str, words, numbers, codes) -> bool:
    """"Which sheets have the specs", "where are the specifications", "what spec sections are there": a question about
    where the specifications are, with no section, code or topic of its own."""
    return bool(_WHERE.search(str(query or ""))) and not numbers and not codes and not [
        w for w in words if w not in _WHERE_STOP and stem(w) not in {stem(x) for x in _WHERE_STOP}]


def where(record: dict, query: str = "") -> dict:
    """Where the specifications are, from the coverage: the sheets that print sections (with the sections each prints),
    the project manual(s), sheets titled as specifications that are not indexed as sections, and every section the
    record holds. Never the whole sheet index."""
    from . import answers
    v = answers._View(record)
    cov = coverage(record)
    found = []
    ds = cov.get("drawing_sheets") or {}
    for row in ds.get("by_section") or []:
        found.append({"what": row["section"], "sheet": row["sheets"], "sheet_id": (row.get("sheet_ids") or [""])[0]})
    for b in cov.get("books") or []:
        found.append({"what": f"project manual {b['name']} ({b['sections']} sections)", "sheet": b["name"]})
    if cov.get("titled_sheets"):
        found.append({"what": "sheets titled as specifications (their text is not indexed as sections: read them)",
                      "sheets": cov["titled_sheets"]})
    if cov.get("spec_note_sheets"):
        found.append({"what": "general notes headed as specifications (notes, not sections)", "sheets": cov["spec_note_sheets"]})
    sections = sorted((e for e in v.E.values() if e["kind"] == "spec"), key=lambda e: e["facts"]["number"])
    status = "ok" if found else "not_in_record"
    out = {"status": status, "query": query, "where": True, "coverage": {k: cov[k] for k in (
               "state", "books", "pending", "drawing_sheets", "titled_sheets", "spec_note_sheets", "sections")},
           "spec_locations": found[:80],
           "all_sections": [{"number": e["facts"]["number"], "title": e["facts"].get("title"),
                             "source": _source_word(e, v)} for e in sections][:80],
           "say": cov["line"].removeprefix("SPECIFICATIONS: "), "sections": [], "conflicts": [], "sources": []}
    if status == "not_in_record":
        out.update(searched=["project manuals", "specification sections printed on drawing sheets",
                             "sheets titled as specifications"],
                   say="No specification is in the set: " + cov["line"].removeprefix("SPECIFICATIONS: "))
    return out


_DIV_TOPIC = {"BID", "BIDDING", "CONTRACT", "CONDITIONS", "SECTION", "SECTIONS", "INCLUDED", "INCLUDE", "INCLUDES", "PACKAGE",
              "THERE", "ANY", "HAVE", "HAS", "DIVISION", "DIVISIONS", "SPEC", "SPECS", "MISSING", "EXIST", "EXISTS"}


def division_answer(v, specs: dict, cov: dict, division: str, query: str, words) -> dict | None:
    """"Is there a Division 07 section?": the plain answer first — the sections the record holds in that division, or
    that it holds none — with the divisions and sections the package does include (from the coverage). None when the
    question asks about content within a division that is present (the ordinary search answers that)."""
    rows = sorted(specs.values(), key=lambda e: e["facts"]["number"])
    in_div = [e for e in rows if str(e["facts"]["number"]).startswith(division)]
    content = [w for w in words if w not in _DIV_TOPIC and stem(w) not in {stem(x) for x in _DIV_TOPIC}]
    if in_div and content:
        return None
    by_div: dict = defaultdict(list)
    for e in rows:
        by_div[str(e["facts"]["number"])[:2]].append(f"{e['facts']['number']} {e['facts'].get('title') or ''}".strip())
    listed = [{"number": e["facts"]["number"], "title": e["facts"].get("title"), "source": _source_word(e, v)} for e in in_div]
    where_line = cov["line"].removeprefix("SPECIFICATIONS: ")
    if in_div:
        lead = (f"Yes — Division {division} has {len(in_div)} section(s) in the record: "
                + "; ".join(f"{x['number']} {x['title'] or ''}".strip() for x in listed[:20]) + ".")
    else:
        lead = (f"No — the record's specifications hold no Division {division} section. The package includes Division"
                f"{'s' if len(by_div) != 1 else ''} {', '.join(sorted(by_div))}." if by_div else
                f"No — no specification section is in the record, so none in Division {division}.")
    return {"status": "ok" if in_div else "not_in_record", "query": query, "division": division, "division_answer": lead,
            "division_sections": listed[:40],
            "included_divisions": [{"division": d, "sections": secs[:30]} for d, secs in sorted(by_div.items())],
            "coverage": {k: cov[k] for k in ("state", "books", "pending", "drawing_sheets", "titled_sheets",
                                             "spec_note_sheets", "sections")},
            "say": where_line[:300], "sections": [], "conflicts": [], "sources": [],
            "searched": ["every specification section in the record (project manuals and sections printed on sheets)"]}


def spec_facts(project_id: str, query: str, *, project_dir: Path | None = None, limit: int = 3) -> dict:
    """The composite specification answer (see the module docstring). status ok | partial | not_in_record."""
    from . import answers, api, storage
    pdir = api._dir(project_id, project_dir)
    record = storage.ensure(pdir)
    if not record:
        return {"status": "not_in_record", "query": query, "sections": [], "conflicts": [], "sources": [],
                "say": "No project record has been built for this project yet."}
    v = answers._View(record)
    E = v.E
    cov = coverage(record)
    specs = {eid: e for eid, e in E.items() if e["kind"] == "spec"}
    spelled = str(query or "")
    for rx, rep in _SPELLED:
        spelled = rx.sub(rep, spelled)          # "w/c ratio" is the water-cement ratio
    numbers, codes, words = _query_terms(spelled)
    asked_stems = {stem(w) for w in words}       # the person's words; an abbreviation's spelled-out words count less
    words = words + [x for w in words for x in _ABBREVIATIONS.get(w, ()) if x not in words]
    if where_asked(query, words, numbers, codes):
        return where(record, query)
    div = re.search(r"\bdiv(?:ision)?\.?\s*(\d{1,2})\b", str(query or ""), re.I)
    if div and not numbers and not codes:
        got = division_answer(v, specs, cov, f"{int(div.group(1)):02d}", query, words)
        if got is not None:
            return got
    base = {"query": query, "coverage": {k: cov[k] for k in ("state", "books", "pending", "drawing_sheets", "cited_not_in_record",
                                                             "titled_sheets", "spec_note_sheets", "sections")},
            # the drawings' own schedules specify products too ("P-1 WATER CLOSET ... BASIS OF DESIGN: TOTO ...")
            "schedule_rows_matching": [] if codes else _schedule_matches(v, words),
            # products the drawings name (finish legends, basis-of-design callouts): a basis-of-design answer never
            # says "none" while a sheet names one
            "drawing_products_matching": drawing_matches(v, record, words, codes)}
    if not specs and base["drawing_products_matching"]:
        say = ("No specification section is in the record (" + cov["line"].removeprefix("SPECIFICATIONS: ").rstrip(".")
               + "); the drawings name the products in drawing_products_matching, with their sheets.")
        return {"status": "not_in_record", **base, "sections": [], "conflicts": [], "say": say,
                "drawing_citations": _citations(record, numbers, codes), "sources": []}
    if not specs:
        say = ("No specification section is in the record: " + cov["line"].removeprefix("SPECIFICATIONS: ")
               + " Do not quote a specification; the drawings' own notes and schedules are what the set states."
               + (" The schedule rows in schedule_rows_matching define it on the drawings." if base["schedule_rows_matching"] else ""))
        cited = _citations(record, numbers, codes)
        titled = [k[6:] for k, e in E.items() if e["kind"] == "sheet" and not e["facts"].get("superseded_by")
                  and _SPEC_TITLE.search(str(e["facts"].get("title") or ""))]
        if titled:
            # the set prints its specifications on sheets the index could not read as sections: those sheets
            out = {"status": "partial", **base, "sections": [], "conflicts": [], "say": say.replace(
                       "Do not quote a specification", "Quote only what the specification sheets named here print"),
                   "missing": ["the specification sheets' text is not indexed as sections: read them"],
                   "drawing_citations": cited, "sources": []}
            return answers._with_relevant(out, [answers.page(v, k, [], "a sheet titled as specifications") for k in titled[:3]])
        return {"status": "not_in_record", **base, "sections": [], "conflicts": [], "say": say,
                "drawing_citations": cited, "sources": []}
    qstems = {stem(w) for w in words}
    scores: dict[str, float] = defaultdict(float)
    why: dict[str, list] = defaultdict(list)
    for n in numbers:
        for eid in specs:
            fn = specs[eid]["facts"]["number"]
            if fn == n or fn.replace(" ", "").startswith(n.replace(" ", "").rstrip("0")) and n.endswith("00"):
                scores[eid] += 10 if fn == n else 4
                why[eid].append("section number")
    code_ids = []
    hw_keys = _hw_terms(query)
    for k in hw_keys:
        hid = f"hardware_set:{k}"
        if hid in E:
            code_ids.append(hid)
            for lk in v.outs(hid, "hardware", "spec") + v.outs(hid, "specified_in", "spec"):
                scores[lk["to"]] += 8 * lk["confidence"]
                why[lk["to"]].append(f"{E[hid]['label']} {lk['method']}")
    for k in codes:
        hits = [eid for eid, e in E.items() if e["kind"] == "code" and e["key"].split("@")[0] == k]
        code_ids += hits
        for cid in hits:
            for lk in v.outs(cid, "specified_in", "spec"):
                scores[lk["to"]] += 8 * lk["confidence"]
                why[lk["to"]].append(f"{E[cid]['label']} {lk['method']}")
        for eid, e in specs.items():
            if k in (e["facts"].get("codes_printed") or []):
                scores[eid] += 3
                why[eid].append(f"prints {k}")
    if qstems:
        for eid, e in specs.items():
            title = _stems(e["facts"].get("title"), _GENERIC_TITLE)
            hit = qstems & title
            if hit:
                scores[eid] += 5 * len(hit)
                why[eid].append("title: " + ", ".join(sorted(hit)).lower())
            prods = " ".join(f"{p.get('manufacturer') or ''} {p.get('product') or ''}" for p in e["facts"].get("products") or [])
            phit = qstems & _stems(prods)
            if phit:
                scores[eid] += 2 * len(phit)
                why[eid].append("product: " + ", ".join(sorted(phit)).lower())
    books_cache = _book_clauses(pdir, record) if any(e["facts"].get("books") for e in specs.values()) else {}
    clause_hits: dict[str, list] = {}
    content = qstems - {stem(w) for w in _GENERIC_TITLE}
    if content:
        for eid, e in specs.items():
            rows = _clauses_for(e["facts"]["number"], record, pdir, books_cache)
            hits, heads, items = [], set(), set()
            for c in rows:
                cs = _stems(c["text"])
                # a clause listing the asked item by its label ("Receptacles: specification grade, …"): the item's clause
                lab = _label(_ITEM_MARK.sub("", (_body_lines(c)[1] or [""])[0], count=1))[0]
                items |= asked_stems & _stems(lab) - {stem(w) for w in _GENERIC_TITLE} - _ATTRIBUTE_STEMS
                n = len(content & cs)
                if n and not (asked_stems & cs) and n < 2:
                    n = 0           # one spelled-out word of "LVT" ("vinyl") is no mention of luxury vinyl tile
                if n:
                    hits.append((n, c))
                    if _is_article(c):
                        heads |= content & cs
            if items:
                scores[eid] += 3 * len(items)
                why[eid].append("item: " + ", ".join(sorted(items)).lower())
            if heads:
                # an article titled with the asked words ("2.8 FLOOR COATINGS") is the section's own subject
                scores[eid] += 2 * len(heads)
                why[eid].append("article: " + ", ".join(sorted(heads)).lower())
            if hits:
                best = max(n for n, _ in hits)
                clause_hits[eid] = [c for n, c in sorted(hits, key=lambda t: -t[0]) if n == best or n >= 2][:30]
                scores[eid] += min(4.0, 1.5 * best + 0.2 * len(hits)) if not scores[eid] else min(3.0, 0.5 * best + 0.1 * len(hits))
                why[eid].append(f"{len(hits)} clause(s) with " + ", ".join(sorted(content & set().union(*(_stems(c['text']) for _, c in hits[:20])))).lower()[:80])
    ranked = sorted((eid for eid in scores if scores[eid] > 0), key=lambda x: (-scores[x], x))
    strong = [eid for eid in ranked if any(w.startswith(("section number", "title", "product", "item")) or " exact_key" in w
                                           or " printed_reference" in w or w.startswith("prints") or " family_match" in w
                                           or " product_match" in w for w in why[eid])]
    chosen = (strong or ranked)[:limit]
    # another section joins the first only when it matches nearly as well (the storefront's "air infiltration" is no
    # answer beside the concrete section's air content)
    chosen = [eid for eid in chosen if scores[eid] >= 0.4 * scores[chosen[0]]] if chosen else chosen
    out_sections = []
    for eid in chosen:
        out_sections.append(_section_view(v, record, specs[eid], pdir, books_cache, codes, code_ids, clause_hits.get(eid),
                                          why[eid], content))
    conflicts = _spec_conflicts(v, record, chosen, code_ids)
    groups = sorted({g for w in words for rule, gs in _TOPIC_GROUPS if rule.match(stem(w)) for g in gs})
    in_group = [e for e in sorted(specs.values(), key=lambda x: x["facts"]["number"])
                if groups and e["facts"]["number"].startswith(tuple(groups))]
    if groups and not in_group:
        # nothing in the group that would specify it: what the same division(s) do hold ("09 22 16, 09 51 13, 09 91 23")
        divs = tuple(sorted({g[:2] for g in groups}))
        in_group = [e for e in sorted(specs.values(), key=lambda x: x["facts"]["number"]) if e["facts"]["number"].startswith(divs)]
    division = [{"number": e["facts"]["number"], "title": e["facts"]["title"], "source": _source_word(e, v)}
                for e in in_group][:30]
    if not chosen:
        say = (f"No specification section in the record matches {query!r}"
               + (f" (searched {cov['sections']} sections: " + cov["line"].removeprefix("SPECIFICATIONS: ") + ")" if cov else "")
               + ". Absence of a section is stated as found here, not as a fact about the design."
               + (" The schedule rows in schedule_rows_matching define it on the drawings." if base["schedule_rows_matching"] else "")
               + (" The drawings name the products in drawing_products_matching (with their sheets)."
                  if base["drawing_products_matching"] else ""))
        return {"status": "not_in_record", **base, "sections": [], "related_division_sections": division,
                "conflicts": [], "say": say, "drawing_citations": _citations(record, numbers, codes), "sources": []}
    weak = not strong
    if weak:
        for s in out_sections:      # sections that only mention the words: the mentions, not the whole section
            s["clauses"], s["products"] = s["clauses"][:4], []
    status = "partial" if weak or books_cache.get("__unreadable__") else "ok"
    res = {"status": status, **base, "sections": out_sections, "conflicts": conflicts,
           "sources": [s["source_ref"] for s in out_sections if s.get("source_ref")]}
    if weak:
        res["say"] = ("No section title, number, product or code matches; these sections only mention the words in "
                      "their clauses. Say which section governs before relying on one.")
    if groups:
        res["related_division_sections"] = division
        if not strong and not any(e["facts"]["number"].startswith(tuple(groups)) for e in specs.values()):
            res["say"] = ((res.get("say") or "") + f" No section in MasterFormat group(s) {', '.join(groups)} (where "
                          f"{', '.join(w.lower() for w in words[:3])} would be specified) is in the record's specifications; "
                          "related_division_sections lists the sections its division does hold.").strip()
    return res


_ROW_DESC = re.compile(r"DESCRIPTION|\bTYPE\b|\bNAME\b|MATERIAL|FIXTURE|\bITEM\b", re.I)


_FAMILY_WORDS = (("ceiling", ("CEIL", "ACT", "ACP", "ACOUSTICAL", "GRID", "LAY")), ("floor", ("FLOOR", "LVT", "VCT", "CARPET", "CPT", "RESILIENT")),
                 ("base", ("BASE",)), ("paint", ("PAINT", "COATING")), ("wall", ("WALL", "FRP", "WAINSCOT")))
_MAKER_COL = re.compile(r"MANUF|\bMFR\b|\bMFG\b|PRODUCT|BASIS|STYLE|MODEL|SERIES|DESCRIPTION|\bTYPE\b", re.I)


def drawing_matches(v, record, words, codes, limit=8) -> list[dict]:
    """What the drawings name as the product for the asked thing: the codes of the asked family or code (ACT-1 for
    "ceiling") with their schedule row's maker / product cells, their legend entry's description and the
    basis-of-design callouts printed with them; then basis-of-design callouts whose heading or text carry the asked
    words. Each with its sheet; basis_of_design when the drawing says so."""
    stems = {stem(w) for w in words} - {stem(w) for w in _GENERIC_TITLE} - {"BASIS", "DESIGN", "BOD", "PRODUCT", "MANUFACTURER"}
    fams = {f for f, keys in _FAMILY_WORDS if any(st.startswith(k) for st in stems for k in keys)}
    # "the VCT": a word that is a code prefix narrows the family to that prefix
    listed = ((((record.get("parts") or {}).get("plans") or {}).get("sheet_specs") or {}).get("drawing_products")) or []
    prefixes = {re.match(r"[A-Z]*", e["key"]).group() for e in v.E.values() if e["kind"] == "code"} | {
        re.match(r"[A-Z]*", canonical(p.get("code") or "")).group() for p in listed if p.get("code")}
    asked_prefixes = {w for w in words if w in prefixes and len(w) >= 2}
    out = []
    for e in v.E.values():
        if e["kind"] != "code":
            continue
        key = e["key"].split("@")[0]
        if asked_prefixes and not codes and re.match(r"[A-Z]*", key).group() not in asked_prefixes:
            continue
        if not ((codes and key in codes) or (not codes and (e["facts"].get("family") in fams or asked_prefixes))):
            continue
        for lk in v.outs(e["id"], "defined_by"):
            t = v.E.get(lk["to"]) or {}
            if t.get("kind") == "row":
                cells = {c: val for c, val in (t["facts"].get("cells") or {}).items() if _MAKER_COL.search(c) and str(val).strip()}
                if cells:
                    text = " · ".join(f"{c}: {val}" for c, val in cells.items())
                    out.append({"code": e["label"], "from": f"schedule row ({t['facts'].get('table_title') or ''})".replace(" ()", ""),
                                "text": text[:300], "basis_of_design": bool(re.search(r"BASIS|\bBOD\b", " ".join(cells), re.I)),
                                "source": v.src((t.get("sources") or [None])[0])})
            elif t.get("kind") == "legend" and t["facts"].get("description"):
                out.append({"code": e["label"], "from": f"legend ({t['facts'].get('legend_title') or ''})".replace(" ()", ""),
                            "text": " ".join(str(t["facts"]["description"]).split())[:300],
                            "basis_of_design": bool(re.search(r"BASIS\s+OF\s+DESIGN|\bB\.?O\.?D\b", str(t["facts"]["description"]), re.I)),
                            "source": v.src((t.get("sources") or [None])[0])})
        for p in e["facts"].get("drawing_products") or []:
            out.append({"code": e["label"], "from": "drawing callout" + (f" ({p['heading']})" if p.get("heading") else ""),
                        "text": p["text"], "basis_of_design": bool(p.get("basis_of_design")), "source": v.src(p.get("source"))})
    seen = {x["text"] for x in out}
    plans = (record.get("parts") or {}).get("plans") or {}
    for p in ((plans.get("sheet_specs") or {}).get("drawing_products")) or []:
        if p["text"] in seen or not stems:
            continue
        if asked_prefixes and not codes and re.match(r"[A-Z]*", canonical(p.get("code") or "")).group() not in asked_prefixes:
            continue
        hit = stems & _stems(f"{p.get('heading') or ''} {p['text']}")
        fam_hit = any(any(st.startswith(k) for k in keys) for f, keys in _FAMILY_WORDS if f in fams
                      for st in _stems(f"{p.get('heading') or ''} {p['text']}"))
        if (codes and canonical(p.get("code") or "") in codes) or hit or fam_hit:
            out.append({"code": p.get("code") or "", "from": "drawing callout" + (f" ({p['heading']})" if p.get("heading") else ""),
                        "text": p["text"], "basis_of_design": bool(p.get("basis_of_design")),
                        "source": v.src({"sheet_id": p["sheet"], "bbox_norm": p.get("bbox"), "text": p["text"]})})
            seen.add(p["text"])
    out.sort(key=lambda x: (not x["basis_of_design"], x.get("code") or "~"))
    return out[:limit]


def _schedule_matches(v, words, limit=5) -> list[dict]:
    """Codes whose schedule row describes the asked thing ("water closet" → P-1 WATER CLOSET), with the row: the
    drawings' schedules specify products too, and a set without a book specifies them only there."""
    want = {stem(w) for w in words} - {stem(w) for w in _GENERIC_TITLE}
    if not want:
        return []
    asked = {canonical(w) for w in words}
    need = min(2, len(want))
    hits = []
    for eid, e in v.E.items():
        if e["kind"] != "code":
            continue
        prefix = re.match(r"[A-Z]*", e["key"]).group()
        for lk in v.outs(eid, "defined_by", "row"):
            row = v.E[lk["to"]]
            desc = " ".join(str(val) for col, val in row["facts"]["cells"].items() if _ROW_DESC.search(col))
            # "the LVT product": the asked word is the code family's own prefix (LVT-1, LVT-2)
            n = len(want & _stems(desc)) + (2 if len(prefix) >= 2 and prefix in asked else 0)
            if n >= need:
                hits.append((n, e["label"], {"code": e["label"], **answers_row(v, lk["to"])}))
                break
    hits.sort(key=lambda t: (-t[0], t[1]))
    return [h[2] for h in hits[:limit]]


def _section_view(v, record, e, pdir, books_cache, codes, code_ids, hits, why, content) -> dict:
    f = e["facts"]
    rows = _clauses_for(f["number"], record, pdir, books_cache)
    by_id, kids = _tree(rows)
    picked = []
    # clauses that print the asked code (with their sub-items), then the clauses that carry the asked words
    asked_sets = {k[13:] for k in code_ids if k.startswith("hardware_set:")}
    for c in rows:
        if codes and set(codes) & set(codes_in(c["text"])):
            picked.append(_cite(v, c, by_id, kids, children=True))
        elif asked_sets and f["number"].startswith("08 71"):
            from .plans import hw_key
            if {hw_key(m.group(1)) for m in _HW_SET.finditer(c["text"])} & asked_sets:
                picked.append(_cite(v, c, by_id, kids, children=True))
    for c in hits or []:
        if all(p["id"] != c["id"] for p in picked):
            picked.append(_cite(v, c, by_id, kids, children=len(kids.get(c["id"], [])) > 0))
    strong = any(w.startswith(("section number", "title", "article", "product", "item")) or "_key" in w or "_match" in w
                 or "printed_reference" in w for w in why)
    # the requirement statements about what was asked, cited by section, article and paragraph
    title_stems = _stems(f.get("title"), _GENERIC_TITLE)
    whole = bool(content) and (content - _REQ_STOP_STEMS) <= title_stems | {stem(w) for w in _GENERIC_TITLE} \
        or (not content and strong)
    reqs = requirements_for(rows, by_id, set(content or ()), title_stems, whole=whole)
    if strong and len(picked) < MAX_CLAUSES:
        # a section asked by number, title or code: its PART 2 (products) articles with their items
        for c in rows:
            if len(picked) >= MAX_CLAUSES:
                break
            if _is_article(c) and str((c.get("path") or [""])[0]).endswith("2") and all(p["id"] != c["id"] for p in picked):
                picked.append(_cite(v, c, by_id, kids, children=True))
    # the basis of design first, distinct from the alternates and "or equal" allowances
    products = [{k: p.get(k) for k in ("code", "manufacturer", "product", "basis_of_design", "role", "article") if p.get(k) is not None}
                | {"source": v.src(p.get("source"), text=False), "clause": _clause_ref(by_id.get(p["clause_id"]) or p)}
                for p in ordered_products(f.get("products") or [])
                if (not codes or not p.get("code") or p.get("code") in codes)
                and (p.get("manufacturer") or str(p.get("product") or "").strip())][:10]
    related = _related(v, e["id"])
    out = {"number": f["number"], "title": f["title"], "source": _source_word(e, v), "matched_by": why[:6],
           "requirements": [_req_view(v, f["number"], r) for r in reqs],
           "sheets": f.get("sheets") or [], "parts": _outline(f.get("outline") or _outline_of(rows)), "clauses": picked[:MAX_CLAUSES],
           "clause_count": f.get("clause_count"), "products": products, "related": related,
           "references_sections": (f.get("part_refs") or [])[:12]}
    if len(picked) > MAX_CLAUSES:
        out["clauses_more"] = len(picked) - MAX_CLAUSES
    if f.get("basis_of_design_manufacturers"):
        out["basis_of_design_manufacturers"] = f["basis_of_design_manufacturers"]
    if f.get("repeated_articles"):
        out["repeated_articles"] = f["repeated_articles"]
    out["source_ref"] = v.src((e.get("sources") or [None])[0])
    return out


_REQ_STOP_STEMS = {stem(w) for w in _REQ_STOP}


def _req_view(v, number, r) -> dict:
    """One requirement statement as answered: the printed sentence, its item / location, numeric limits, a drawing
    pointer, and its reference "<section> <article>.<paragraph>" with the sheet or book page that prints it."""
    sheet = r.get("sheet_id") or ""
    out = {"ref": f"{number} {r['ref']}".strip(), "article": r["article"], "text": r["text"],
           "sheet": v.number.get(sheet, sheet), "sheet_id": sheet, "page": r.get("page"), "bbox": r.get("bbox")}
    for k in ("label", "condition", "values", "pointer", "book"):
        if r.get(k):
            out[k] = r[k]
    if r.get("under"):
        out["under"] = r["under"]
    out["part"] = {"PART 1": "general", "PART 2": "products", "PART 3": "execution"}.get(r.get("part"), "")
    return out


def _related(v, sid) -> dict:
    E = v.E
    codes, rows, sheets, keynotes, hw, openings = [], [], [], [], [], []
    for lk in v.ins(sid):
        frm = E.get(lk["from"]) or {}
        kind = frm.get("kind")
        item = {"id": lk["from"], "label": frm.get("label"), "how": lk["method"], "confidence": lk["confidence"],
                "source": v.src(lk.get("source"))}
        if kind == "code":
            item["sheets"] = v.sheets(lk["from"])[:8]
            codes.append(item)
            for d in v.outs(lk["from"], "defined_by", "row"):
                if len(rows) < 12:
                    rows.append(answers_row(v, d["to"]))
        elif kind == "hardware_set":
            item["openings"] = [E.get(x["from"], {}).get("label") for x in v.ins(lk["from"], "hardware", "opening")][:30]
            hw.append(item)
        elif kind == "note":
            keynotes.append(item | {"text": str((frm.get("facts") or {}).get("text") or "")[:200]})
        elif kind == "opening":
            openings.append(item)
        elif kind == "sheet":
            sheets.append(item)
        elif kind == "row":
            rows.append(answers_row(v, lk["from"]))
        else:
            keynotes.append(item)
    for lk in v.outs(sid, "shown_on"):
        n = v.number.get(lk["to"][6:], lk["to"][6:])
        if n not in [s.get("label") for s in sheets]:
            sheets.append({"id": lk["to"], "label": n, "how": "printed on this sheet"})
    used = []
    for c in codes:
        for s in c.get("sheets") or []:
            if s not in used:
                used.append(s)
    return {"codes": codes[:20], "schedule_rows": rows[:12], "sheets": sheets[:12], "code_sheets": used[:20],
            "keynotes": keynotes[:12], "hardware_sets": hw[:20], "openings": openings[:30]}


def answers_row(v, row_id):
    from .answers import _row_view
    return _row_view(v, row_id)


def _spec_conflicts(v, record, spec_ids, code_ids) -> list[dict]:
    about = set(spec_ids) | set(code_ids)
    for sid in spec_ids:
        about |= {lk["from"] for lk in v.ins(sid, "specified_in") if v.E.get(lk["from"], {}).get("kind") == "code"}
    out = []
    for cf in record.get("conflicts") or []:
        if cf["about"] in about and cf.get("status") == "open":
            out.append({"about": v.label(cf["about"]), "field": cf["field"],
                        "values": [{"value": x.get("value"), "source": v.src(x.get("source"))} for x in cf["values"]][:4]})
    for u in record.get("unresolved") or []:
        if u["entity_id"] in about and u["kind"] in ("spec_code_unused", "spec_link_ambiguous", "spec_citation_unresolved"):
            out.append({"about": v.label(u["entity_id"]), "field": u["kind"], "why": u["why"],
                        "suggested_action": u.get("suggested_action") or ""})
    for sid in spec_ids:
        f = (v.E.get(sid) or {}).get("facts") or {}
        if f.get("repeated_articles"):
            out.append({"about": v.label(sid), "field": "repeated_articles",
                        "why": f"The section prints articles {', '.join(f['repeated_articles'][:8])} more than once; the "
                               "copies may differ (another product, an alternate). Read both before relying on one."})
    return out[:20]


def _citations(record, numbers, codes) -> list[dict]:
    """Drawing citations of specification sections (printed 'REFER TO SPECIFICATION SECTION 230593'), for a set with
    no section to read: what the drawings say about where the requirement lives."""
    from . import answers
    v = answers._View(record)
    out = []
    for e in v.E.values():
        cites = (e.get("facts") or {}).get("spec_citations_unresolved") or []
        for n in cites:
            if numbers and n not in numbers:
                continue
            if codes and e.get("kind") == "code" and e["key"].split("@")[0] not in codes:
                continue
            out.append({"cited_section": n, "by": e.get("label"), "kind": e.get("kind"),
                        "source": v.src((e.get("sources") or [None])[0])})
            if len(out) >= 12:
                return out
    return out
