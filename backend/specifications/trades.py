"""Trade-by-trade and topic-by-topic views of an indexed specification, built on its sections and clauses.

The index already cuts a book into sections (CSI headings), then Parts, Articles and items, each clause cited to its
page (structure.py). This module adds the views an estimator asks through, without re-reading the book:

* trade  -> the sections that trade prices (MasterFormat number ranges, or the title's words when a book numbers its
  own way), plus the sections those sections point to ("Section 07 92 00"), plus the Division 01 general requirements
  that govern every trade (submittals, quality, substitutions, closeout).
* section -> its articles ("1.4 SUBMITTALS", "2.2 MATERIALS", "3.3 INSTALLATION"), each with the clauses under it.
* topic  -> the same articles picked by what they are about (submittals, warranty, products, testing, ...), so one call
  finds "flooring warranties" across every flooring section and the Division 01 warranty section.

Everything is derived from the stored generation (no new index, no model call); cached per generation.
Classification is a reading aid, not scope responsibility: who furnishes or installs is in the clauses themselves.
"""
from __future__ import annotations

import re
from collections import defaultdict

# MasterFormat 2016 number prefixes (digits only) by catalog trade id (trade_catalog.TRADES). Longer prefixes are more
# specific; a section can belong to more than one trade (07 21 00 insulation is also waterproofing & insulation).
TRADE_SECTIONS: dict[str, tuple[str, ...]] = {
    "general conditions": ("015", "016", "017"),
    "demolition": ("0241", "0280", "0281", "0282", "0283", "0284", "0285", "0286", "0287"),
    "concrete": ("03",),
    "masonry": ("04",),
    "structural steel": ("051", "052", "053", "054", "055", "057"),
    "carpentry": ("061", "0615", "0616", "0617", "0618"),
    "wood base": ("062",),
    "casework": ("064", "0641", "1232", "1236"),
    "waterproofing": ("071", "0725", "0726", "0727", "079"),
    "insulation": ("0721", "0722", "0781", "0784"),
    "roofing": ("073", "0741", "075", "076", "077", "0722"),
    "siding": ("0742", "0744", "0746"),
    "doors": ("081", "083", "0871", "0874", "0879"),
    "windows": ("085", "0856"),
    "glazing": ("084", "086", "088"),
    "drywall": ("0921", "0922", "0924", "0926", "0929", "0540", "0541", "0542"),
    "flooring": ("093", "0962", "0963", "0964", "0965", "0966", "0967", "0968", "0969"),
    "acoustical ceiling": ("0951", "0953", "0954"),
    "wall covering": ("0972", "0973", "0974", "0975", "0977"),
    "paint": ("099",),
    "specialties": ("10",),
    "equipment": ("11",),
    "furnishings": ("12",),
    "special construction": ("13",),
    "conveying": ("14",),
    "fire sprinkler": ("21",),
    "plumbing": ("22",),
    "mechanical": ("23",),
    "electrical": ("26",),
    "low voltage": ("27", "281", "282", "283"),
    "fire alarm": ("2831", "2846"),
    "sitework": ("31", "321", "322", "323", "324", "325", "326", "327", "33"),
    "landscaping": ("328", "329"),
}
TRADE_SECTIONS["doors and windows"] = TRADE_SECTIONS["doors"] + TRADE_SECTIONS["windows"]

# Words a section title uses when the book does not number sections the MasterFormat way.
TITLE_WORDS: dict[str, tuple[str, ...]] = {
    "flooring": ("flooring", "carpet", "resilient", "tile", "terrazzo", "floor covering"),
    "drywall": ("gypsum board", "drywall", "metal framing", "metal stud", "partitions"),
    "paint": ("painting", "coatings", "paint"),
    "acoustical ceiling": ("acoustical ceiling", "acoustical panel", "suspended ceiling", "ceiling suspension"),
    "wall covering": ("wall covering", "wallcovering"),
    "doors": ("doors", "door hardware", "hollow metal", "frames"),
    "windows": ("windows",),
    "glazing": ("glazing", "storefront", "curtain wall", "entrances"),
    "roofing": ("roofing", "roof", "shingles", "flashing and sheet metal"),
    "waterproofing": ("waterproofing", "dampproofing", "air barrier", "sealants", "joint sealants"),
    "insulation": ("insulation",),
    "concrete": ("concrete", "reinforcing"),
    "masonry": ("masonry", "brick", "unit masonry"),
    "structural steel": ("structural steel", "metal fabrications", "steel joist", "steel deck"),
    "carpentry": ("rough carpentry", "wood framing", "sheathing"),
    "casework": ("casework", "millwork", "countertops", "architectural woodwork"),
    "plumbing": ("plumbing",),
    "mechanical": ("hvac", "heating", "ventilating", "air conditioning", "ductwork"),
    "electrical": ("electrical", "lighting", "panelboards", "wiring"),
    "fire sprinkler": ("sprinkler", "fire suppression", "fire protection"),
    "fire alarm": ("fire alarm", "fire detection"),
    "low voltage": ("communications", "structured cabling", "access control", "security", "audio"),
    "sitework": ("earthwork", "paving", "site utilities", "grading", "excavation"),
    "landscaping": ("planting", "irrigation", "landscap"),
    "demolition": ("demolition", "abatement"),
    "specialties": ("toilet accessories", "toilet compartments", "signage", "lockers", "fire extinguisher"),
    "general conditions": ("temporary facilities", "temporary", "cleaning", "waste management"),
}

# What an article is about, from its title ("1.4 SUBMITTALS" -> submittals). An article can carry several topics.
TOPICS: dict[str, str] = {
    "scope": r"SUMMARY|SCOPE|SECTION INCLUDES|WORK INCLUDED|DESCRIPTION|RELATED (?:WORK|SECTIONS|REQUIREMENTS)|ALLOWANCE|ALTERNATE|UNIT PRICE",
    "submittals": r"SUBMITTAL|SHOP DRAWING|PRODUCT DATA|SAMPLES",
    "products": r"MANUFACTURER|PRODUCT|MATERIAL|SYSTEM|EQUIPMENT|COMPONENT|ACCESSOR|FABRICATION|FINISH|MIX|SCHEDULE|SUBSTITUT",
    "quality": r"QUALITY|TEST|INSPECT|MOCK.?UP|QUALIFICATION|CERTIF|FIELD QUALITY",
    "installation": r"INSTALL|EXECUTION|APPLICATION|ERECTION|PREPARATION|EXAMINATION|PROTECTION|CLEANING|ADJUST|TOLERANCE|CONSTRUCTION",
    "delivery": r"DELIVER|STORAGE|HANDLING",
    "warranty": r"WARRANT|GUARANT",
    "conditions": r"FIELD CONDITIONS|PROJECT CONDITIONS|SITE CONDITIONS|COORDINATION|SEQUENC|SCHEDULING|MEETING",
    "performance": r"PERFORMANCE|DESIGN (?:REQUIREMENTS|CRITERIA)|REGULATORY|CODE",
    "closeout": r"CLOSEOUT|MAINTENANCE|EXTRA (?:MATERIALS|STOCK)|OPERATION|ATTIC STOCK|SPARE",
    "references": r"REFERENCE|APPLICABLE PUBLICATIONS|STANDARDS|DEFINITIONS",
}
_TOPIC_RE = {k: re.compile(v) for k, v in TOPICS.items()}
# Division 01 sections that govern each topic for every trade (MasterFormat digits prefixes).
GENERAL_FOR_TOPIC: dict[str, tuple[str, ...]] = {
    "scope": ("0110", "0111", "0112", "0114", "0120", "0121", "0122", "0123"),
    "submittals": ("0133",),
    "products": ("0125", "0160", "0162", "0166"),
    "quality": ("0140", "0141", "0142", "0143", "0145"),
    "installation": ("0171", "0173", "0174", "0176"),
    "delivery": ("0166",),
    "warranty": ("017836", "0178"),
    "conditions": ("0131", "0132", "0135", "0150", "0152", "0156"),
    "performance": ("0141", "0142"),
    "closeout": ("0177", "0178", "0179"),
    "references": ("0142",),
}
ARTICLE = re.compile(r"^\s*(\d{1,2})\s?\.\s?(\d{1,2})\s+(.+)$")
_PART = re.compile(r"^PART\s+(\d)", re.I)


def digits(number) -> str:
    return re.sub(r"\D", "", str(number or ""))


def trades_of(number, title="") -> list[str]:
    """Catalog trade ids a section belongs to, most specific first."""
    d = digits(number)
    found = []
    if len(d) >= 6:
        scored = [(len(p), t) for t, ps in TRADE_SECTIONS.items() for p in ps if d.startswith(p) and t != "doors and windows"]
        found = [t for _, t in sorted(scored, key=lambda x: -x[0])]
    if not found and title:
        low = " " + re.sub(r"[^a-z ]", " ", str(title).lower()) + " "
        found = [t for t, words in TITLE_WORDS.items() if any(" " + w in low for w in words)]
    return list(dict.fromkeys(found))


def topics_of(title: str) -> list[str]:
    up = str(title or "").upper()
    return [k for k, rx in _TOPIC_RE.items() if rx.search(up)]


_CACHE: dict = {}


def _layout(generation):
    """Per section: its articles in order. Cached per generation id (generations are immutable)."""
    if generation.id in _CACHE:
        return _CACHE[generation.id]
    page_of = {b.id: sorted({c.page_ordinal for c in b.citations}) for b in generation.blocks}
    by_section = defaultdict(list)
    for c in generation.clauses:
        by_section[c.section_id].append(c)
    articles = {}
    for sid, rows in by_section.items():
        out, index = [], {}
        for c in rows:
            path = tuple(c.path or ())
            if not path or path[0] == "Source furniture":
                continue
            part = _PART.match(path[0] or "")
            key = path[:2] if len(path) >= 2 and re.fullmatch(r"\d{1,2}\.\d{1,2}", path[1] or "") else None
            if key is None:
                continue
            if key not in index:
                head = c.text_raw.strip().splitlines()[0] if len(path) == 2 else ""
                m = ARTICLE.match(head)
                title = (m.group(3) if m else head).strip()[:120]
                index[key] = len(out)
                out.append({"article": key[1], "part": int(part.group(1)) if part else None, "title": title,
                            "clause_ids": [], "pages": set()})
            art = out[index[key]]
            if not art["title"] and len(path) == 2:
                m = ARTICLE.match(c.text_raw.strip().splitlines()[0])
                art["title"] = (m.group(3) if m else c.text_raw.strip()[:120]).strip()
            art["clause_ids"].append(c.id)
            for b in c.block_ids:
                art["pages"].update(page_of.get(b, ()))
        for a in out:
            a["topics"] = topics_of(a["title"])
            # Part 2 is Products and Part 3 Execution in the three-part format: "2.2 ASPHALT SHINGLES" is a product
            # article and "3.9 HIP AND RIDGE" an installation one even when the title says neither.
            if a["part"] == 2 and "products" not in a["topics"]:
                a["topics"].append("products")
            if a["part"] == 3 and not set(a["topics"]) & {"installation", "quality"}:
                a["topics"].append("installation")
            pages = sorted(a.pop("pages"))
            a["pages"] = [pages[0], pages[-1]] if pages else []
        articles[sid] = out
    if len(_CACHE) >= 8:
        _CACHE.pop(next(iter(_CACHE)))
    _CACHE[generation.id] = articles
    return articles


def section_articles(generation, section_id) -> list[dict]:
    return _layout(generation).get(section_id, [])


def _references_out(generation, section_ids) -> dict:
    """Sections the given sections point to, with the citing section numbers."""
    numbers = {s.id: s.number for s in generation.sections}
    out = defaultdict(set)
    for c in generation.clauses:
        if c.section_id not in section_ids:
            continue
        for r in c.references:
            if r.kind == "section" and r.status == "resolved_in_source":
                for t in r.target_section_ids:
                    if t not in section_ids:
                        out[t].add(numbers.get(c.section_id))
    return out


def packet(generation, trade: str, topic: str | None = None) -> dict:
    """One book's view for a trade: its sections with their articles (only the topic's, when one is given), the sections
    they point to, and the Division 01 sections that govern the topic (or all of Division 01 without one)."""
    sections = list(generation.sections)
    clause_count = defaultdict(int)
    for c in generation.clauses:
        clause_count[c.section_id] += 1

    def row(s, **extra):
        arts = section_articles(generation, s.id)
        if topic:
            arts = [a for a in arts if topic in a["topics"]]
        return {"section_id": s.id, "number": s.number, "title": s.title, "clauses": clause_count[s.id],
                "articles": [{k: a[k] for k in ("article", "title", "topics", "pages")} | {"first_clause_id": a["clause_ids"][0],
                              "clause_count": len(a["clause_ids"])} for a in arts], **extra}

    own = [s for s in sections if trade in trades_of(s.number, s.title)]
    own_ids = {s.id for s in own}
    pointed = _references_out(generation, own_ids)
    by_id = {s.id: s for s in sections}
    referenced = [row(by_id[t], cited_by=sorted(n for n in pointed[t] if n)) for t in pointed if t in by_id
                  and not digits(by_id[t].number).startswith("01")]
    general_prefixes = GENERAL_FOR_TOPIC.get(topic) if topic else ("01",)
    general = [s for s in sections if any(digits(s.number).startswith(p) for p in general_prefixes or ())]
    general_rows = [row(s, applies_to="all trades (Division 01)") for s in general]
    if topic:
        # Division 01 sections are named for the topic; keep the whole section when no article title says so.
        for r, s in zip(general_rows, general):
            if not r["articles"]:
                r["articles"] = [{k: a[k] for k in ("article", "title", "topics", "pages")} | {
                    "first_clause_id": a["clause_ids"][0], "clause_count": len(a["clause_ids"])}
                    for a in section_articles(generation, s.id)][:12]
    return {"source_sha256": generation.source_sha256, "generation_id": generation.id,
            "sections": [row(s) for s in own], "referenced_sections": referenced, "general_requirements": general_rows}


def coverage(generation) -> dict:
    """Trades the book has sections for, and the sections no trade claims."""
    counts, unmapped = defaultdict(list), []
    for s in generation.sections:
        ts = trades_of(s.number, s.title)
        for t in ts:
            counts[t].append(s.number or s.title)
        if not ts and not digits(s.number).startswith(("00", "01")):
            unmapped.append({"section_id": s.id, "number": s.number, "title": s.title})
    return {"trades": {t: v for t, v in counts.items()}, "unmapped_sections": unmapped}


def scope_clause_ids(generation, trade: str, *, include_referenced=True, include_general=False) -> set:
    """Clauses a trade-scoped search looks in."""
    own = {s.id for s in generation.sections if trade in trades_of(s.number, s.title)}
    ids = set(own)
    if include_referenced:
        general = {s.id for s in generation.sections if digits(s.number).startswith("01")}
        ids |= set(_references_out(generation, own)) - general
    if include_general:
        ids |= {s.id for s in generation.sections if digits(s.number).startswith("01")}
    return {c.id for c in generation.clauses if c.section_id in ids}
