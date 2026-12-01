"""More printed facts for the project record (called from facts.build, one sheet at a time): elevations and datums,
every row of a criteria block or code table, referenced documents and consultants, and the materials each discipline
names for an assembly component. Every fact keeps its sheet, box and printed quote; differences between sheets are
raised as conflicts (`conflicts`), never resolved here.

    elevation   value as printed (18'-0", 3416.79), elevation_of (LEVEL 01, T.O. PARAPET, finished floor, benchmark),
                elevation_kind: absolute (a surveyed elevation above the civil / survey vertical datum), reference (the
                drawings' own project datum: LEVEL 1 = 0'-0", FINISHED FLOOR = 100'-0"), relative (a level or top-of
                marker measured from that reference datum: LAB LEVEL 4'-0", JOIST BEARING +12'-0")
    criteria rows   every row under a criteria / code-analysis / cover / flow-test heading, with the heading and the
                group rows above it (ENTIRE BUILDING > DESIGN DENSITY: .10 GPM/SQ.FT.), whatever the discipline
    referenced_document   each printed mention of a geotechnical report, survey, testing agency or special
                inspections, with its author, date and report number where printed
    assembly components   wall sheathing, roof deck, insulation, vapor retarder, slab, studs: the material each sheet
                names, with the discipline that names it

Nothing here is tuned to one set: the forms are the general ones drawings print (a level marker's name over its
value, `LABEL = VALUE`, a civil spot elevation with its code, an outline list under a heading, a consultant line).
"""
from __future__ import annotations

import re
from collections import defaultdict

from .schema import canonical, digest

# ── elevations ──────────────────────────────────────────────────────────────

_FTIN = (r"(?P<sign>\+/-|±|[+-])?\s?(?P<ft>\d{1,4})\s?['’]\s?-?\s?(?P<inch>\d{1,2}(?:\.\d+)?)"
         r"(?:\s+(?P<fr>\d{1,2}/\d{1,3}))?\s?(?:\"|''|”)?")
# what an elevation marker is printed for: levels and floors, tops / bottoms of elements, bearing, datums, benchmarks
_LEVEL_WORDS = (r"\bLEVEL\b|\bLVL\.?\b|\b(?:FIRST|SECOND|THIRD|FOURTH|FIFTH|SIXTH|GROUND|MAIN|UPPER|LOWER|\d(?:ST|ND|RD|TH))\s+"
                r"(?:FLOOR|FLR\.?)\b|\bFLOOR\s+\d|\bMEZZ(?:ANINE)?\b|\bPENTHOUSE\b|\bBASEMENT\b|"
                r"^\W*(?:HIGH\s+|LOW\s+|MAIN\s+|UPPER\s+|LOWER\s+)?ROOF(?:\s+LEVEL)?\W*$|"
                r"^\W*(?:FINISH(?:ED)?\s+|EXIST(?:ING)?\.?\s+|AVG\.?\s+|AVERAGE\s+)?GRADE\W*$|\bPLATE\b|"
                r"\bRIDGE\b|\bEAVE\b|\bPARAPET\b|\bBEARING\b|\bBRG\.?\b")
_FLOOR_WORDS = r"\bF\.\s?F\.(?:\s?E\.?)?|\bFFE\b|\bFF\b|\bFIN(?:ISH)?(?:ED)?\.?\s*FL(?:OO)?R\.?|\bFINISH(?:ED)?\s+FLOOR\b"
KIND_MEANING = {
    "absolute": "a surveyed elevation above the civil / survey vertical datum (feet above sea level), as civil and "
                "survey sheets print it",
    "reference": "the drawings' own project datum (the architectural / structural reference level, e.g. finished "
                 "floor = 100'-0\" or Level 1 = 0'-0\"), not a height above sea level",
    "relative": "a level or top-of marker measured from the drawings' reference datum (e.g. +4'-0\" above Level 1)",
}


def _feet(m) -> float | None:
    d = m.groupdict()
    if d.get("dec"):
        n = float(d["dec"])
        return -n if d.get("dsign") == "-" else n
    if d.get("io") is not None and d.get("ft") is None:
        n = float(d["io"]) / 12        # a marker printed in inches only ("LEVEL 1" over "0"")
        return -n if d.get("isign") == "-" else n
    if d.get("ft") is None:
        return None
    inch = float(d.get("inch") or 0)
    if d.get("fr"):
        a, b = d["fr"].split("/")
        inch += float(a) / float(b) if float(b) else 0
    n = float(d["ft"]) + inch / 12
    return -n if (d.get("sign") or "") == "-" else n


def elevation_kind(value_m, label: str, text: str) -> str:
    """absolute | reference | relative (see KIND_MEANING) of one printed elevation."""
    d = value_m.groupdict()
    n = _feet(value_m)
    t = (label + " " + text).upper()
    if d.get("dec"):
        whole = d["dec"].split(".")[0]
        if re.search(r"\bASSUMED\b|\bPROJECT\s+DATUM\b|\bREFERENCE\b", t) or n in (0.0, 100.0):
            return "reference"
        return "absolute" if len(whole) >= 3 else "relative"
    if re.search(r"\bREFERENCE\b|\bDATUM\b", t) and not d.get("sign"):
        return "reference"
    if n is not None and abs(n) >= 300:
        return "absolute"           # a feet-inches elevation above sea level (845'-6")
    if n in (0.0, 100.0) and not d.get("sign"):
        return "reference"
    return "relative"


def _above(ctx, ln):
    """The line printed directly over `ln` (its plan_index link, else by geometry)."""
    a = ctx.line(ln.above)
    if a is not None and a.rot == ln.rot:
        return a
    h = ln.box[3] - ln.box[1]
    best = None
    for o in ctx.lines:
        if not o.box or o is ln or o.rot != ln.rot:
            continue
        gap = ln.box[1] - o.box[3]
        if gap < -h * 0.3 or gap > h * 2.5:
            continue
        if min(o.box[2], ln.box[2]) - max(o.box[0], ln.box[0]) <= -0.004:
            continue
        if best is None or o.box[3] > best.box[3]:
            best = o
    return best


# ── criteria blocks and code tables ─────────────────────────────────────────

_TABLE_HEAD = re.compile(
    r"^(?:[A-Z0-9]{1,3}[.)]\s*)?(?P<h>"
    r"(?:[A-Z][A-Z/&'.()-]*\s+){0,5}(?:DESIGN\s+)?(?:CRITERIA|DESIGN\s+DATA|DESIGN\s+PARAMETERS|DESIGN\s+INFORMATION)"
    r"(?:\s+(?:SCHEDULE|TABLE|SUMMARY))?"
    r"|(?:[A-Z]+\s+){0,3}CODE\s+(?:ANALYSIS|SUMMARY|DATA|INFORMATION|REVIEW|COMPLIANCE)(?:\s+[A-Z0-9 &/-]{0,40})?"
    r"|(?:BUILDING|PROJECT)\s+DATA"
    r"|(?:MINIMUM\s+)?(?:CONCRETE|CLEAR|REINFORC\w*|REBAR)\s+(?:CONCRETE\s+)?COVER(?:\s+(?:REQUIREMENTS|SCHEDULE|TABLE))?"
    r"|(?:HYDRANT\s+)?(?:WATER\s+)?FLOW\s+TEST(?:\s+(?:DATA|RESULTS|INFORMATION|SUMMARY))?"
    r"|WATER\s+SUPPLY\s+(?:DATA|INFORMATION)|HYDRAULIC\s+(?:DESIGN\s+)?(?:DATA|CRITERIA|INFORMATION|SUMMARY)"
    r"|[A-Z][A-Z0-9 ,&/'()-]{2,50}\s+\|\s+[A-Z]{2,6}\s+(?:CHAPTER|SECTION|TABLE)\s+[\dA-Z.]+"
    r")\s*[:.]?\s*$")
_SHEET_NO = re.compile(r"^\W*[A-Z]{1,3}-?\d{1,3}(?:\.\d{1,2})?[A-Z]?\W*$")


# ── referenced documents and consultants ────────────────────────────────────

_REF_KINDS = [
    ("geotechnical report", re.compile(r"\bGEO-?TECH\w*|\bSOILS?\s+(?:REPORT|ENGINEER\w*|INVESTIGATION|EXPLORATION|STUDY|"
                                       r"CONSULTANT|EVALUATION)\b|\bSUBSURFACE\s+(?:INVESTIGATION|EXPLORATION)\b")),
    ("survey", re.compile(r"\bSURVEY(?:ED|OR|ORS|ING)?\b|\bLAND\s+SURVEY")),
    ("testing agency", re.compile(r"\bTESTING\s+(?:AGENCY|AGENCIES|LAB(?:ORATORY|ORATORIES|S)?|FIRM)\b|\bINSPECTION\s+AGENCY\b")),
    ("special inspections", re.compile(r"\bSPECIAL\s+INSPECT\w*")),
]
_GENERIC_FIRM = {"GEOTECH", "GEOTECHNICAL", "GEO", "TECHNICAL", "ENGINEERING", "ENGINEERS", "ENGINEER", "INC", "LLC",
                 "PLLC", "PC", "LLP", "LTD", "CORP", "CORPORATION", "CO", "COMPANY", "GROUP", "ASSOCIATES", "CONSULTANTS",
                 "CONSULTANT", "CONSULTING", "SURVEY", "SURVEYS", "SURVEYING", "SURVEYORS", "LAND", "LABORATORY",
                 "LABORATORIES", "LAB", "LABS", "TESTING", "AND", "&", "THE", "OF", "REPORT", "SERVICES", "SOILS", "SOIL",
                 "MATERIALS", "ENVIRONMENTAL", "PROFESSIONAL", "CIVIL", "STRUCTURAL", "INSPECTION", "INSPECTIONS",
                 "SPECIAL", "AGENCY", "AGENCIES", "FOR", "THIS", "PROJECT", "A", "AN", "BY", "DATED", "PREPARED", "INVESTIGATION",
                 "TESTER", "TESTERS", "INSPECTOR", "INSPECTORS", "QUALIFIED", "CERTIFIED", "INDEPENDENT", "OWNER", "OWNERS"}


def author_key(author: str) -> frozenset:
    """The distinctive words of a firm name (LIBERTY GEOTECHNICAL ENGINEERING, INC. → {LIBERTY})."""
    words = re.findall(r"[A-Z0-9&']+", str(author or "").upper())
    return frozenset(w for w in words if w not in _GENERIC_FIRM and len(w) > 1 and not w.isdigit())


def reference_conflicts(facts: list[dict]) -> list[dict]:
    """One document named with different authors (or one author's report with different dates / numbers) on
    different sheets."""
    out = []
    cols = ("value", "unit", "qualifier", "sheet_id", "sheet_no", "bbox_norm", "quote")
    by_kind = defaultdict(list)
    for f in facts:
        if f["topic"] == "referenced_document" and f.get("author") and f.get("doc_kind") != "consultant":
            by_kind[f["doc_kind"]].append(f)
    for kind, rows in by_kind.items():
        clusters: list[dict] = []
        for f in rows:
            k = author_key(f["author"])
            c = next((c for c in clusters if c["key"] & k), None)
            if c is None:
                clusters.append({"key": set(k), "facts": [f]})
            else:
                c["key"] |= k
                c["facts"].append(f)
        sheets = {f["sheet_id"] for c in clusters for f in c["facts"]}
        if len(clusters) > 1 and len(sheets) > 1:
            vals = [c["facts"][0] for c in clusters][:6]
            out.append({"id": "fcf_" + digest(["referenced_document", kind, sorted(" ".join(sorted(c["key"])) for c in clusters)]),
                        "topic": "referenced_document", "key": f"{kind}: author",
                        "values": [{k: v[k] for k in cols} for v in vals],
                        "why": f"the sheets name {len(clusters)} different authors for the {kind}: "
                               + "; ".join(f"{c['facts'][0]['author']} ({c['facts'][0]['sheet_no'] or c['facts'][0]['sheet_id']})"
                                           for c in clusters[:6])})
        for c in clusters:
            for field, word in (("date", "dates"), ("report_no", "report numbers")):
                distinct = {}
                for f in c["facts"]:
                    if f.get(field):
                        distinct.setdefault(f[field], f)
                if len(distinct) > 1:
                    out.append({"id": "fcf_" + digest(["referenced_document", kind, field, sorted(c["key"]), sorted(distinct)]),
                                "topic": "referenced_document", "key": f"{kind}: {field}",
                                "values": [{k: v[k] for k in cols} for v in list(distinct.values())[:6]],
                                "why": f"the {kind} by {c['facts'][0]['author']} is printed with {len(distinct)} different {word}"})
    return out


# ── general information blocks (cover / G sheets) ───────────────────────────
# The named information blocks of the general sheets (GENERAL INFORMATION, NOTIFICATIONS, PROJECT TEAM, HAZARDOUS
# MATERIALS, PROJECT DESCRIPTION): every paragraph and row under its heading, verbatim; a facility classification
# ("CLASSIFIED AS A CHILD OCCUPIED FACILITY"), the specification divisions a note refers to, and each project-team
# row (HAZMAT: <firm>) as a consultant.


# ── geotechnical / foundation design values ─────────────────────────────────
# Each printed foundation design statement whole (with the lines that continue it): allowable bearing and its
# short-term (wind / seismic) increase, slab-on-grade design live load, modulus of subgrade reaction, frost depth,
# lateral earth / passive pressure, friction coefficient, settlement, overexcavation. The value as printed with its unit.


# ── assembly components ─────────────────────────────────────────────────────

_WOOD_PANEL = r"\bPLYWOOD\b|\bPLY\b|\bOSB\b|\bAPA\b|\bCDX\b|\bZIP\b|\bSTRUCTURAL\s+PANELS?\b|\bWOOD\s+(?:SHEATHING|DECK\w*)\b"
COMPONENTS = {
    "roof_deck": {
        "rx": re.compile(r"\bROOF\s+(?:DECK(?:ING)?|SHEATHING)\b|\b(?:METAL|STEEL|MTL\.?|PLYWOOD|WOOD|CONCRETE|GYPSUM)\s+"
                         r"(?:ROOF\s+)?DECK(?:ING)?\b|\bDECK(?:ING)?\b"),
        "needs_roof": True,
        "materials": {"steel deck": r"\bSTEEL\b|\bMETAL\b|\bMTL\.?\b|\bGALV\w*|\b\d{2}\s?GA\b|\bVLI\b|\bWIDE\s+RIB\b|"
                                    r"\bTYPE\s+[BNF]\b(?=.*DECK)",
                      "wood structural panel": _WOOD_PANEL,
                      "concrete": r"\bCONCRETE\b|\bCONC\.?\b",
                      "gypsum / cementitious deck": r"\bGYPSUM\s+(?:ROOF\s+)?DECK|\bTECTUM\b|\bCEMENTITIOUS\b|\bWOOD\s+FIBER\b"},
    },
    "wall_sheathing": {
        "rx": re.compile(r"\bSHEATHING\b|\bSHTG\.?\b|\bSHTHG\.?\b"),
        "not": re.compile(r"\bROOF\s+SHEATHING\b|\bFLOOR\s+SHEATHING\b|\bROOF\b"),
        "materials": {"gypsum sheathing": r"\bGYPSUM\b|\bGYP\.?\b|\bGLASS[- ]?MAT\b|\bDENS[- ]?GLASS\b|\bDENS[- ]?ELEMENT\b",
                      "wood structural panel": _WOOD_PANEL + r"|\bWOOD\b",
                      "rigid foam sheathing": r"\bXPS\b|\bEPS\b|\bPOLYISO\w*|\bFOAM\b",
                      "cement board": r"\bCEMENT\w*\s+BOARD\b"},
    },
    "insulation": {
        "rx": re.compile(r"\bINSULAT\w*\b|\bINSUL\.?\b|\bBATTS?\b"),
        "not": re.compile(r"\bPIPE\s+INSUL|\bDUCT\w*\s+INSUL|\bINSULATED\s+(?:GLASS|GLAZING|PANEL|METAL|DOOR|PIPE|DUCT)|"
                          r"\bINSULATING\s+GLASS|\bTHERMALLY\s+INSULATED\b|\bINSULATOR|\bELECTRICAL\b"),
        "materials": {"batt": r"\bBATTS?\b|\bFIBERGLASS\b|\bFIBER\s+GLASS\b|\bMINERAL\s+(?:WOOL|FIBER)\b|\bBLANKET\b|\bSOUND\s+ATTEN\w*",
                      "rigid board": r"\bRIGID\b|\bXPS\b|\bEPS\b|\bPOLYISO\w*|\bEXTRUDED\b|\bEXPANDED\b|\bFOAM\s?BOARD\b|\bC\.\s?I\.",
                      "spray foam": r"\bSPRAY\w*\b"},
    },
    "vapor_retarder": {
        "rx": re.compile(r"\bVAPOU?R\s+(?:RETARDER|BARRIER)S?\b|\bAIR\s*(?:&|AND)\s*VAPOU?R\b"),
        "materials": {"polyethylene": r"\bPOLY(?:ETHYLENE)?\b|\bVISQUEEN\b",
                      "self-adhered membrane": r"\bSELF[- ]ADHER\w*",
                      "named product": r"\bSTEGO\b|\bVAPORBLOCK\b|\bPERMINATOR\b"},
    },
    "slab": {
        "rx": re.compile(r"\bSLABS?(?:[- ]ON[- ]GRADE)?\b|\bS\.?O\.?G\.?\b"),
        "not": re.compile(r"\bSLAB\s+(?:EDGE|DEPRESSION|OPENING|PENETRATION|JOINT)S?\b|\bSAW\s?CUT|\bEXISTING\s+SLAB\b|\bCURB\b"),
        "materials": {"welded wire reinforcement": r"\bW\.?W\.?[FMR]\.?\b|\bWELDED\s+WIRE\b|\b\d{1,2}\s?X\s?\d{1,2}\s*-\s*W?\d",
                      "bar reinforcement": r"#\s?\d{1,2}\s*@\s*\d{1,2}",
                      "fiber reinforcement": r"\bFIBER(?:MESH)?\s+REINF\w*|\bMACRO\s?-?\s?FIBERS?\b|\bSYNTHETIC\s+FIBERS?\b"},
    },
    "studs": {
        "rx": re.compile(r"\bSTUDS?\b|\bCFMF\b|\bCOLD[- ]FORMED\b"),
        "not": re.compile(r"\bSHEAR\s+STUDS?\b|\bHEADED\s+STUDS?\b|\bWELDED\s+STUDS?\b|\bSTUD\s+(?:ANCHOR|BOLT|WELD)S?\b|\bNELSON\b"),
        "materials": {"steel studs": r"\bMETAL\s+STUDS?\b|\bSTEEL\s+STUDS?\b|\bMTL\.?\s+STUDS?\b|\bCFMF\b|\bCOLD[- ]FORMED\b|\bGA\b|\bGAUGE\b|\bMILS?\b",
                      "wood studs": r"\bWOOD\s+STUDS?\b|\b2\s?X\s?[4-8]\b"},
    },
}
_THICK = re.compile(r"(?<![\d/.-])(?P<t>\d{1,2}(?:\s\d/\d)?|\d/\d|\d{1,2}\.\d)\s*(?:\"|”|''|IN\.?\b|INCH(?:ES)?\b)\s*(?:THICK\w*\s+)?"
                    r"(?:(?:N\.?W\.?|NORMAL\s+WEIGHT|L\.?W\.?|LIGHT\s?WEIGHT)\s+)?(?:CONC(?:RETE)?\.?\s+)?(?:RECESSED\s+)?SLAB")
_THICK_AFTER = re.compile(r"\bSLAB(?:[- ]ON[- ]GRADE)?\s+(?:SHALL?\s+BE\s+)?(?:A\s+)?(?:MIN(?:IMUM|\.)?\s+)?(?P<t>\d{1,2}(?:\s\d/\d)?)\s*"
                          r"(?:\"|”|IN\.?\b|INCH(?:ES)?\b)\s*(?:THICK|MIN)")
_GAUGE = re.compile(r"(?<![\d/])(?P<g>\d{2})\s*-?\s*(?:GA\.?|GAUGE|GAGE)\b|\b(?P<m>\d{2,3})\s*MILS?\b")
_MIL = re.compile(r"(?<![\d/.])(?P<m>\d{1,2})\s*-?\s*MILS?\b")
_RVAL = re.compile(r"\bR\s?-?\s?(?P<r>\d{1,2}(?:\.\d)?)\b")
_LOCATION = [("on grade", r"\bON[- ]GRADE\b|\bS\.?O\.?G\b|\bBELOW\s+SLAB\b|\bUNDER\s?SLAB\b|\bSUB-?GRADE\b|\bGRANULAR\b|"
                          r"\bFOUNDATION\b|\bFOOTING\b|\bPERIMETER\b|\bBELOW\s+GRADE\b"),
             ("roof", r"\bROOF\w*\b|\bDECK\b|\bCEILING\b|\bATTIC\b"),
             ("exterior wall", r"\bEXTERIOR\s+(?:[A-Z.]+\s+){0,2}(?:WALLS?|STUDS?|SHEATHING|FRAMING)\b|\bEXT\.?\s+WALLS?\b|\bVENEER\b|\bBACK-?UP\b|\bBEARING\s+WALLS?\b|"
                               r"\bLOAD[- ]BEARING\b"),
             ("interior partition", r"\bPARTITIONS?\b|\bINTERIOR\s+(?:WALLS?|STUDS?)\b|\bNON-?BEARING\b|\bACOUSTIC\w*\b|\bSOUND\b")]


def _source_discipline(ctx, titles: str) -> str:
    if re.search(r"\bSPECIFICATIONS?\b|\bSPECS\b|\bPROJECT\s+MANUAL\b", titles):
        return "specifications"
    return ctx.discipline or "general"


def _component_dims(comp: str, text: str) -> dict:
    d = {}
    if comp == "slab":
        th = [m.group("t") for m in _THICK.finditer(text)] + [m.group("t") for m in _THICK_AFTER.finditer(text)]
        if th:
            d["thickness"] = sorted({f'{t}"' for t in th})
    if comp in ("studs", "roof_deck"):
        g = [m.group("g") + " GA" if m.group("g") else m.group("m") + " MIL" for m in _GAUGE.finditer(text)]
        if g:
            d["gauge"] = sorted(set(g))
    if comp == "vapor_retarder":
        mils = [m.group("m") for m in _MIL.finditer(text)]
        if mils:
            d["mil"] = sorted({f"{m} mil" for m in mils})
    if comp == "insulation":
        rv = [m.group("r") for m in _RVAL.finditer(text)]
        if rv:
            d["r_value"] = sorted({f"R-{r}" for r in rv})
    if comp in ("wall_sheathing", "roof_deck"):
        th = re.findall(r"(?<![\d/])(\d/\d{1,2}|\d(?:\s\d/\d)?)\s*(?:\"|”|IN\.?\b)", text)
        if th and comp == "wall_sheathing":
            d["thickness"] = sorted({f'{t}"' for t in th})
    return d


def assembly_facts(ctx, titles: str, skip=frozenset()):
    """The material each sheet names for an assembly component (see the module doc): one fact per component, material
    and location per sheet, with the discipline that names it."""
    disc = _source_discipline(ctx, titles)
    if disc in ("electrical", "plumbing", "mechanical", "telecommunications", "fire_protection", "technology"):
        return
    roof_sheet = bool(re.search(r"\bROOF\b", titles))
    seen = set()
    for ln in ctx.lines:
        if not ln.box or ln.i in skip or len(ln.up) < 4:
            continue
        up = ln.up
        hits = [c for c, spec in COMPONENTS.items() if spec["rx"].search(up) and not (spec.get("not") and spec["not"].search(up))]
        if not hits:
            continue
        lines = [ln]
        nxt = ctx.line(ln.below)
        if nxt is not None and re.search(r"[,]\s*$|\b(?:WITH|OF|AND|OR|OVER|ON)\s*$", up) and len(nxt.up) < 90:
            lines.append(nxt)
        text = " ".join(x.up for x in lines)
        context = text
        cur, hops = ln, 0
        while hops < 6:
            a = ctx.line(cur.above)
            if a is None or abs(a.box[0] - ln.box[0]) > 0.05:
                break
            context = a.up + " " + context
            cur, hops = a, hops + 1
        heading = ctx.heading(ln)
        for comp in hits:
            spec = COMPONENTS[comp]
            if spec.get("needs_roof") and not re.search(r"\bROOF\s+(?:DECK|SHEATHING)", up):
                if not (roof_sheet or re.search(r"\bROOF", context + " " + heading)):
                    continue
                if re.search(r"\bFLOOR\s+DECK|\bCOMPOSITE\s+DECK|\bCONCRETE\s+ON\b|\bDECK\s+(?:ABOVE|BELOW)\b", up):
                    continue
            mats = sorted({m for m, rx in spec["materials"].items() if re.search(rx, text)})
            dims = _component_dims(comp, text)
            if comp == "studs" and not dims.get("gauge"):
                continue        # a stud mention without its gauge names no material to compare
            if comp == "slab" and not (dims or mats):
                continue
            if not mats and not dims:
                continue
            loc = next((name for name, rx in _LOCATION if re.search(rx, text)), "")
            if not loc and comp in ("vapor_retarder", "insulation", "studs"):
                loc = next((name for name, rx in _LOCATION if re.search(rx, context + " " + heading + " " + titles)), "")
            if comp == "roof_deck":
                loc = "roof"
            summary = ", ".join(mats + [", ".join(v) for v in dims.values()])
            key = (comp, summary, loc)
            if key in seen:
                continue
            seen.add(key)
            ctx.add(comp, summary, "", f"{disc}{(' ' + loc) if loc else ''}: {' '.join(text.split())[:120]}", lines, "assembly",
                    extra={"component": comp.replace("_", " "), "materials": mats, "dims": dims, "location": loc,
                           "source_discipline": disc})


_COMPARE = ("architectural", "structural", "specifications", "general", "interiors")      # civil slabs are paving


def assembly_conflicts(facts: list[dict], discipline_of: dict | None = None) -> list[dict]:
    """A component the disciplines name differently: architectural steel decking vs structural plywood roof sheathing,
    15 mil vs 10 mil under-slab vapor retarder, 4" vs 5" slab on grade, 18 GA vs 20 GA exterior studs. Compared per
    component and location between disciplines (never within one discipline's own sheets, where a set legitimately
    names several), each value with its source."""
    out = []
    cols = ("value", "unit", "qualifier", "sheet_id", "sheet_no", "bbox_norm", "quote")
    groups = defaultdict(lambda: defaultdict(list))
    for f in facts:
        if f["topic"] in COMPONENTS and f.get("source_discipline") in _COMPARE:
            groups[(f["topic"], f.get("location") or "")][f["source_discipline"]].append(f)
        elif f["topic"] == "roof_system" and discipline_of is not None:
            d = discipline_of.get(f["sheet_id"]) or "general"
            if d in _COMPARE:
                groups[("roof_system", "roof")][d].append(f)
    for (comp, loc), by_disc in groups.items():
        if len(by_disc) < 2:
            continue
        aspects = [("materials", lambda f: set(f.get("materials") or []))] if comp != "roof_system" else \
            [("system", lambda f: {canonical(f["value"])})]
        if comp != "roof_system":
            aspects += [(k, (lambda k: lambda f: set((f.get("dims") or {}).get(k) or []))(k))
                        for k in ("thickness", "gauge", "mil", "r_value")]
        if comp in ("insulation", "studs", "vapor_retarder") and not loc:
            continue        # an insulation / stud / retarder named for no location compares with nothing
        for aspect, get in aspects:
            # a discipline's general requirement ("ALL ROOF SHEATHING SHALL BE ...") speaks for it over its details
            sets = {}
            for d, fs in by_disc.items():
                fs = [f for f in fs if d != "general" or len(f["quote"].split()) >= 5]
                rule = [f for f in fs if re.search(r"\bSHALL\b|\bALL\b|\bTYP(?:ICAL|\.)?\b", f["quote"].upper())]
                sets[d] = set().union(*(get(f) for f in (rule if any(get(f) for f in rule) else fs)))
            sets = {d: s for d, s in sets.items() if s}
            if len(sets) < 2:
                continue
            discs = sorted(sets)
            disjoint = [(a, b) for i, a in enumerate(discs) for b in discs[i + 1:] if not (sets[a] & sets[b])]
            if not disjoint:
                continue
            if comp in ("insulation",) and aspect == "materials":
                continue        # batts in the cavity and rigid board outside are one assembly, not a conflict
            vals = []
            for d in discs:
                f = next((f for f in by_disc[d] if get(f)), None)
                if f is not None:
                    vals.append({**{k: f[k] for k in cols}, "qualifier": f"{d}: {f['qualifier']}"[:300]})
            label = comp.replace("_", " ")
            out.append({"id": "fcf_" + digest(["assembly", comp, loc, aspect, sorted((d, sorted(s)) for d, s in sets.items())]),
                        "topic": comp, "key": f"{label}{(' ' + loc) if loc else ''}: {aspect}",
                        "values": vals[:6],
                        "why": f"the {label}{(' (' + loc + ')') if loc else ''} is named differently by discipline: "
                               + "; ".join(f"{d} {', '.join(sorted(sets[d]))}" for d in discs)})
    return out


# ── conditional code notes ──────────────────────────────────────────────────
# A note whose requirement depends on a condition ("PROJECTS WITH FEWER THAN 50 HEADS DO NOT REQUIRE ENGINEERED
# DRAWINGS PER 61G15", "IF SYSTEM PRESSURE EXCEEDS 100 PSI, … SHALL BE …", "WHERE …, PROVIDE … PER NFPA 13"): one fact
# holding the condition, the requirement and the rule it cites, so an answer never states the requirement without its
# condition. The threshold's quantity (sprinkler heads, occupants, square feet) is matched to the set's own statements
# of it (`condition_deciders`): "THIS PROJECT IS UNDER 50 SPRINKLER HEADS", "(42) SPRINKLER HEADS", "HEADS: 42".

_CMP = (r"(?:FEWER|LESS|MORE|GREATER)\s+THAN|UNDER|OVER|BELOW|ABOVE|EXCEED(?:S|ING)?|AT\s+LEAST|NOT\s+(?:MORE|LESS)\s+THAN|"
        r"NOT\s+EXCEEDING|UP\s+TO")
MAX_CONDITIONS = 40
_UNIT_WORDS = {"PSI", "PSF", "KSI", "SF", "SQ", "SQUARE", "FEET", "FOOT", "FT", "INCHES", "INCH", "IN", "GPM", "MPH", "DEGREES",
               "PERCENT", "LBS", "POUNDS", "VOLTS", "AMPS", "KVA", "CFM", "STORIES", "STORY", "HOURS", "MINUTES"}


def _meets(cmp_: str, v: float, n: float) -> bool:
    if cmp_ in ("fewer than", "less than", "under", "below", "fewer", "less"):
        return v < n
    if cmp_ in ("more than", "greater than", "over", "above", "exceeds", "exceeding", "exceed"):
        return v > n
    if cmp_ in ("at least", "more", "greater"):
        return v >= n
    return v <= n           # up to, not more than, not exceeding


def condition_deciders(facts: list[dict], lines_by_sheet: dict) -> None:
    """The set's own statements of each condition's threshold quantity (a head count, an occupant load, an area), on the
    condition facts as `deciding` [{text, sheet_no, value}]; `decided`: met / not met / mixed by the printed counts."""
    conds = [f for f in facts if f["topic"] == "code_condition" and f.get("threshold")]
    for f in conds[:MAX_CONDITIONS]:
        th = f["threshold"]
        words = [w for w in th["quantity"].upper().split() if len(w) >= 3]
        if f.get("applies_stated"):
            f["deciding"] = [{"text": f["text"][:200], "sheet_id": f["sheet_id"], "sheet_no": f["sheet_no"],
                              "bbox_norm": f["bbox_norm"], "stated": "the note itself states this set's condition"}]
        if not words or words[-1] in _UNIT_WORDS or not words[-1].endswith("S") or len(words[-1]) < 4:
            continue        # a pressure, area, speed or length threshold is no count the set states as such
        last = re.escape(words[-1][:-1])
        full = r"\s+".join(re.escape(w[:-1] if w is words[-1] else w) for w in words)
        # a count of the quantity as such: "(42) SPRINKLER HEADS", "42 NEW SPRINKLER HEADS", "TOTAL HEADS: 42",
        # "NUMBER OF HEADS = 42" (never a size callout "1" RUNOUTS (1 HEAD)")
        rx = re.compile(r"(?:\((?P<a>\d{1,5})\)|(?<![\d.,/'\"-])(?P<b>\d{1,3}(?:,\d{3})+|\d{1,5}))\s+(?:(?:NEW|TOTAL|EXISTING|"
                        r"ADDITIONAL|RELOCATED)\s+)?(?:[A-Z-]+\s+){0,2}?" + full + r"S?\b|\b(?:TOTAL|NUMBER\s+OF|NO\.\s+OF|QTY\.?\s+(?:OF\s+)?)\s*"
                        r"(?:[A-Z-]+\s+){0,2}?" + last + r"S?\s*[:=]?\s*(?P<c>\d{1,5})\b|\b" + last
                        + r"S?\s*(?:COUNT|TOTAL|QTY|QUANTITY)\s*[:=]?\s*(?P<d>\d{1,5})\b")
        got = []
        for sheet, (number, rows) in lines_by_sheet.items():
            for text, box in rows:
                m = rx.search(text)
                if not m or text == f["text"][:len(text)]:
                    continue
                before = text[:m.start()]
                if re.search(r"(?:" + _CMP + r"|\bOR)\s*$", before) or re.match(r"\s*OR\s+(?:MORE|FEWER|LESS)", text[m.end():]):
                    continue        # another threshold, not a count
                if re.search(r"\d\s*[\"”]|\d/\d", text):
                    continue        # a pipe or runout size line
                v = m.group("a") or m.group("b") or m.group("c") or m.group("d")
                got.append({"text": text[:200], "sheet_id": sheet, "sheet_no": number, "bbox_norm": box,
                            "value": float(v.replace(",", ""))})
                if len(got) >= 6:
                    break
            if len(got) >= 6:
                break
        if got:
            f.setdefault("deciding", []).extend(got)
            ok = [_meets(th["comparator"], g["value"], th["number"]) for g in got]
            f["decided"] = "met" if all(ok) else "not met" if not any(ok) else "mixed"
        elif not f.get("applies_stated"):
            f["deciding_missing"] = f"the set prints no count of {th['quantity']}"


# ── code equivalences ───────────────────────────────────────────────────────
# Values stated in different terms that imply each other: a seismic use group or an importance factor implies a risk
# category (ASCE 7 Table 1.5-2; IBC 2003 Table 1604.5 for the seismic use group). A stated risk category that none of
# them allows is a conflict with both sources and the rule used.

SUG_RC = {"I": {"I", "II"}, "II": {"III"}, "III": {"IV"}}
IE_RC = {1.0: {"I", "II"}, 1.25: {"III"}, 1.5: {"IV"}}
IS_RC = {0.8: {"I"}, 1.0: {"II"}, 1.1: {"III"}, 1.2: {"IV"}}
IW_RC = {0.87: {"I"}, 0.77: {"I"}, 1.0: {"II"}, 1.15: {"III", "IV"}}
EQUIV_RULES = {
    "seismic_use_group": "IBC 2003 Table 1604.5 / ASCE 7-02: Seismic Use Group I = Risk (Occupancy) Category I-II, "
                         "II = III, III = IV",
    "ie": "ASCE 7 Table 1.5-2: seismic importance factor Ie 1.0 = Risk Category I-II, 1.25 = III, 1.5 = IV",
    "is": "ASCE 7 Table 1.5-2: snow importance factor Is 0.8 = Risk Category I, 1.0 = II, 1.1 = III, 1.2 = IV",
    "iw": "ASCE 7-05 Table 6-1: wind importance factor Iw 0.87 (0.77 hurricane) = Category I, 1.0 = II, 1.15 = III-IV",
}
_ROMAN = {"1": "I", "2": "II", "3": "III", "4": "IV"}
_SUG = re.compile(r"\bSEISMIC\s+USE\s+GROUP\b\W{0,6}(?:IS\s+)?(?P<v>III|II|I|[1-3])(?![A-Z0-9])")
_IMP = re.compile(r"(?:\bIMPORTANCE\s+FACTOR\b\s*[,(]?\s*(?:\(?\s*I\s?(?P<s1>[ESW])\s*\)?)?|(?<![A-Z])I\s?(?P<s2>[ESW])(?![A-Z]))"
                  r"\s*[,:=]?\s*(?:I\s?[ESW]\s*)?[:=]?\s*(?P<v>\d(?:\.\d{1,2})?)(?![\d.])")
_RC = re.compile(r"\b(?:RISK|OCCUPANCY)\s+CATEGORY\b\W{0,6}(?:IS\s+)?(?P<v>IV|III|II|I|[1-4])(?![A-Z0-9])")


def _cats(c: set) -> str:
    return " or ".join(sorted(c, key=lambda x: ("I", "II", "III", "IV").index(x)))


def _implied(f) -> list[tuple[str, set, str]]:
    """(printed value, risk categories implied, rule key) a fact states, from its quote and qualifier."""
    text = " ".join(f"{f.get('qualifier') or ''} | {f.get('quote') or ''}".upper().split())
    out = []
    for m in _SUG.finditer(text):
        v = _ROMAN.get(m.group("v"), m.group("v"))
        if v in SUG_RC:
            out.append((f"Seismic Use Group {v}", SUG_RC[v], "seismic_use_group"))
    for m in _IMP.finditer(text):
        sym = m.group("s1") or m.group("s2")
        if sym is None:
            head = text[:m.start()]
            sym = {"seismic": "E", "snow_load": "S", "wind": "W"}.get(f["topic"]) or (
                "E" if "SEISMIC" in head else "S" if "SNOW" in head else "W" if "WIND" in head else None)
        if sym is None:
            continue
        v = float(m.group("v"))
        table = {"E": IE_RC, "S": IS_RC, "W": IW_RC}[sym]
        if v in table:
            out.append((f"I{sym.lower()} = {m.group('v')}", table[v], f"i{sym.lower()}"))
    return out


_COLS = ("unit", "qualifier", "sheet_id", "sheet_no", "bbox_norm", "quote")


def equivalence_conflicts(facts: list[dict]) -> list[dict]:
    """A stated risk category against the seismic use group and importance factors the set states (see the note); and
    those indirect statements against each other when no category is stated."""
    explicit, implied, seen = {}, [], set()
    for f in facts:
        text = " ".join(f"{f.get('qualifier') or ''} | {f.get('quote') or ''}".upper().split())
        m = _RC.search(text)
        v = (_ROMAN.get(str(f["value"]), str(f["value"])) if f["topic"] == "risk_category"
             else _ROMAN.get(m.group("v"), m.group("v")) if m else "")
        if v in ("I", "II", "III", "IV"):
            explicit.setdefault(v, f)
        for printed, cats, rule in _implied(f):
            if (printed, f["sheet_id"]) not in seen:
                seen.add((printed, f["sheet_id"]))
                implied.append((printed, cats, rule, f))
    if not implied:
        return []
    stated = set(explicit)
    if stated:
        bad = [x for x in implied if not (x[1] & stated)]
    else:
        if set.intersection(*(x[1] for x in implied)):
            return []
        bad = implied
    if not bad:
        return []
    values = [{"value": f"Risk Category {v}", **{k: f[k] for k in _COLS}, "stated": True} for v, f in explicit.items()]
    values += [{"value": f"{p} (implies Risk Category {_cats(c)})", **{k: f[k] for k in _COLS}, "rule": EQUIV_RULES[r]}
               for p, c, r, f in bad[:6]]
    rules = list(dict.fromkeys(EQUIV_RULES[x[2]] for x in bad))
    implies = "; ".join(f"{p} on {f['sheet_no'] or f['sheet_id']} implies Risk Category {_cats(c)}" for p, c, _, f in bad[:4])
    why = (f"the set states Risk Category {', '.join(sorted(stated))} "
           f"({', '.join(f['sheet_no'] or f['sheet_id'] for f in explicit.values())}), but {implies}" if stated
           else f"the set's statements imply different risk categories: {implies}")
    return [{"id": "fcf_" + digest(["risk_equivalence", sorted(stated), sorted(x[0] for x in bad)]), "topic": "risk_category",
             "topics": ["risk_category", "seismic", "snow_load", "wind", "code_analysis", "design_load", "construction_type"],
             "key": "code equivalence", "values": values[:8], "rules": rules, "why": f"{why}. Rule: {' | '.join(rules)}"}]


_SPRINKLER_ALLOWANCE = re.compile(r"\bS1\b|\bSM\b|\(S\)|\bSPRINKLER(?:ED)?\s+(?:INCREASE|BONUS|ALLOWANCE)|\bINCREASE\s+FOR\s+"
                                  r"(?:AUTOMATIC\s+)?SPRINKLER|\bSPRINKLER\s+(?:AREA|HEIGHT|STORY)\s+INCREASE")


def sprinkler_allowance_conflicts(facts: list[dict]) -> list[dict]:
    """The set states the building is not sprinklered while its code analysis takes a sprinkler allowance (an S / S1 /
    SM tabular value, a sprinkler area or height increase): both cannot hold."""
    nos = [f for f in facts if f["topic"] == "sprinklered" and f["value"] == "no"]
    if not nos:
        return []
    takes = [f for f in facts if f["topic"] in ("allowable_area", "allowable_height", "allowable_stories", "code_analysis")
             and _SPRINKLER_ALLOWANCE.search(f"{f.get('qualifier') or ''} {f.get('quote') or ''} {f.get('text') or ''}".upper())]
    if not takes:
        return []
    cols = ("value",) + _COLS
    return [{"id": "fcf_" + digest(["sprinkler_allowance", nos[0]["sheet_id"], takes[0]["quote"]]), "topic": "sprinklered",
             "topics": ["sprinklered", "construction_type", "allowable_area", "allowable_height", "allowable_stories",
                        "code_analysis"],
             "key": "sprinkler allowance", "values": [{k: nos[0][k] for k in cols}, *({k: t[k] for k in cols} for t in takes[:3])],
             "why": "the set states the building is not sprinklered, but its code analysis takes a sprinkler allowance (IBC "
                    "504 / 506 tabular S values and sprinkler increases require an automatic sprinkler system throughout)"}]


def occupancy_use_conflicts(facts: list[dict]) -> list[dict]:
    """An occupancy group printed with a use word naming another group on one line ("A-3 BUSINESS")."""
    out = []
    for f in facts:
        g = f.get("use_word_group")
        if f["topic"] == "occupancy" and g and not str(f["value"]).startswith(g):
            out.append({"id": "fcf_" + digest(["occupancy_use", f["value"], f["sheet_id"], f["quote"]]), "topic": "occupancy",
                        "key": "group vs use",
                        "values": [{"value": f"Group {f['value']}", **{k: f[k] for k in _COLS}},
                                   {"value": f"use {f['use_word']} (Group {g})", **{k: f[k] for k in _COLS}}],
                        "why": f"occupancy Group {f['value']} is printed with the use {f['use_word']}, which is Group {g} "
                               "(IBC Chapter 3 use and occupancy classification)"})
    return out[:6]
