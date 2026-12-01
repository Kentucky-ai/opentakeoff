"""Project facts: the printed key-value statements of a plan set, read deterministically from the index before the
agent sees anything.

Every sheet's indexed lines (plan_index pages: visible text only where the reading's visibility step ran) and its
vector-grid tables are read for label → value statements: code summaries and analyses, life-safety and area
tabulations, structural design criteria and general notes, MEP and fire-protection design data, site data, scope
statements, and each sheet's issue block, revision entries and stamps. A fact keeps its sheet, box and printed
quote; units are normalized; the same topic printed with different values is a conflict, never silently picked.

    fact      {id, topic, group, value, unit, number, qualifier, sheet_id, sheet_no, bbox_norm, quote, via}
    conflict  {id, topic, key, values[{value, unit, sheet_id, sheet_no, bbox_norm, quote}], why}
    sheet issue  {latest{purpose, date, rev, source}, entries[], stamps[], status, visibility}

`project_facts(project_id, topic)` is the composite the agent reads: topic by name, synonym or free text, its facts,
conflicts and what was read (coverage). Nothing here is tuned to one set: labels, units and layouts are the general
forms drawings print them in ("LABEL: VALUE", a value beside or under its label, "VALUE LABEL", a sentence, a
tabulation row).
"""
from __future__ import annotations

import re
from collections import defaultdict

from .schema import canonical, digest

RIGHT_GAP = 0.14            # a value printed beside its label: at most this far right, on the same baseline
BELOW_GAP = 0.03            # the line under a label (plan_index's own `below` link is preferred)
TITLE_BLOCK_X = 0.80        # issue / revision entries sit right of this (a right-hand title block) …

# ── topics ──────────────────────────────────────────────────────────────────
# topic: (group, single-valued?, synonyms). Single-valued topics conflict whenever two printed values disagree under
# the same qualifier; multi-valued topics (concrete strengths, occupant loads by space) conflict only when the same
# qualifier carries two values.
TOPICS: dict[str, tuple[str, bool, tuple[str, ...]]] = {
    "construction_type": ("code", True, ("construction type", "type of construction", "construction classification",
                                         "building type", "type ii", "type v", "fire resistance type")),
    "occupancy": ("code", False, ("occupancy", "occupancy group", "occupancy classification", "use group",
                                  "use classification", "classified", "classification", "group b", "assembly",
                                  "business")),
    "occupant_load": ("code", False, ("occupant load", "occupants", "occupancy load", "how many people", "capacity",
                                      "number of occupants", "people")),
    "sprinklered": ("code", True, ("sprinklered", "sprinklers", "sprinkler system", "fire suppression",
                                   "suppression", "fully sprinklered", "nfpa 13")),
    "building_area": ("code", False, ("building area", "total area", "gross area", "square footage", "square feet",
                                      "how big", "size of the building", "floor area", "building size", "sf")),
    "scope_area": ("scope", False, ("scope area", "area of work", "work area", "area of alteration", "area of renovation", "renovation area", "alteration area",
                                    "scope of work area", "how big is the renovation", "remodel area")),
    "area_not_in_scope": ("scope", False, ("not in contract", "not in scope", "nic area", "area not in contract")),
    "allowable_area": ("code", False, ("allowable area", "tabular area", "allowable floor area")),
    "site_area": ("site", False, ("site area", "lot area", "parcel", "acres", "impervious")),
    "area": ("code", False, ("area",)),
    "stories": ("code", True, ("stories", "story", "number of floors", "floors", "levels")),
    "building_height": ("code", True, ("building height", "height above grade", "height")),
    "alteration_level": ("code", True, ("alteration level", "level of alteration", "level 2 alteration",
                                        "level 3 alteration", "existing building code")),
    "risk_category": ("structural", True, ("risk category", "occupancy category", "importance")),
    "governing_code": ("code", False, ("code", "codes", "building code", "governing codes", "applicable codes",
                                       "ibc", "nfpa", "which code", "code edition")),
    "live_load": ("structural", False, ("live load", "floor load", "floor live load", "roof live load", "psf",
                                        "design loads", "loads")),
    "dead_load": ("structural", False, ("dead load", "collateral load", "superimposed dead load", "self weight")),
    "snow_load": ("structural", False, ("snow load", "ground snow", "flat roof snow", "pg", "pf", "snow")),
    "wind": ("structural", False, ("wind", "wind speed", "basic wind speed", "ultimate wind speed", "exposure",
                                   "wind exposure", "wind load")),
    "seismic": ("structural", False, ("seismic", "site class", "sds", "sd1", "seismic design category",
                                      "earthquake")),
    "soil_bearing": ("structural", True, ("soil bearing", "bearing pressure", "allowable bearing", "bearing capacity",
                                          "soil", "foundation design", "geotechnical")),
    "concrete_strength": ("structural", False, ("concrete strength", "f'c", "fc", "compressive strength", "concrete",
                                                "psi", "mix")),
    "masonry_strength": ("structural", False, ("masonry strength", "f'm", "fm", "cmu strength", "grout strength",
                                               "masonry", "grout")),
    "rebar": ("structural", False, ("rebar", "reinforcing", "reinforcing steel", "a615", "grade 60", "fy")),
    "steel_grade": ("structural", False, ("steel", "steel grade", "structural steel", "a992", "a36", "a500", "a53",
                                          "f1554", "anchor rods", "hss")),
    "voltage": ("electrical", False, ("voltage", "service voltage", "volts", "phase", "120/208", "277/480",
                                      "electrical service")),
    "service": ("electrical", False, ("service", "electrical service", "service size", "main service", "amps")),
    "panel_rating": ("electrical", False, ("bus rating", "main breaker", "mcb", "mlo", "main lugs", "panel rating",
                                           "aic", "kaic", "panel")),
    "panel_load": ("electrical", False, ("panel load", "connected load", "demand load", "total load", "kva",
                                         "load on panel", "panel")),
    "sprinkler_density": ("fire_protection", False, ("design density", "density", "gpm/sf", "sprinkler density",
                                                     "sprinkler design")),
    "hazard_classification": ("fire_protection", False, ("hazard", "light hazard", "ordinary hazard",
                                                         "hazard classification", "sprinkler design")),
    "sprinkler_design_area": ("fire_protection", False, ("remote area", "design area", "hydraulic remote area",
                                                         "sprinkler design")),
    "sprinkler_coverage": ("fire_protection", False, ("coverage", "max coverage", "coverage per head",
                                                      "sprinkler design")),
    "hose_allowance": ("fire_protection", False, ("hose stream", "hose allowance", "hose", "sprinkler design")),
    "fire_protection_system": ("fire_protection", False, ("system type", "wet pipe", "dry pipe", "sprinkler system")),
    "water_pressure": ("plumbing", False, ("water pressure", "static pressure", "residual pressure", "pressure")),
    "zoning": ("site", False, ("zoning", "zoning district", "zone")),
    "parking": ("site", False, ("parking", "parking spaces", "stalls")),
    "flood_zone": ("site", True, ("flood zone", "flood")),
    "landscape": ("landscape", False, ("trees", "shrubs", "landscape", "plantings")),
    "scope_description": ("scope", False, ("scope", "scope of work", "project description", "what is the project about",
                                           "description of work", "project scope")),
    "issue_purpose": ("issue", False, ("issue", "issued for", "issue status", "set status", "bid set", "permit set",
                                       "construction documents", "what is this set", "issue purpose", "released",
                                       "for construction", "bid package", "status")),
    "issue_date": ("issue", False, ("issue date", "date issued", "issued", "date")),
    "revision": ("issue", False, ("revision", "revisions", "revised", "rev", "addendum", "rfi", "asi", "bulletin")),
    "stamp": ("issue", False, ("stamp", "stamps", "not for construction", "not released for construction",
                               "reference only", "for reference only", "released for construction", "preliminary",
                               "released", "for construction")),
    # every row of a design criteria block whose heading names no single load (DESIGN CRITERIA, MEZZANINE under the
    # loads): kept as printed, never filed under a load it does not name
    "design_load": ("structural", False, ("design loads", "design criteria", "structural design criteria", "loads",
                                          "floor loads", "design load")),
    "rain_load": ("structural", False, ("rain load", "rain", "ponding")),
    "design_basis": ("structural", False, ("asce 7", "asce", "design basis", "design code", "structural code",
                                           "code edition", "load standard")),
    # roofs: slope, system, insulation, underlayment, as printed on roof plans, sections, notes and sheet specs
    "roof_slope": ("roof", False, ("roof slope", "roof pitch", "pitch", "slope", "slope of the roof", "roof slopes")),
    "roof_system": ("roof", False, ("roof system", "roof type", "roofing", "roof", "roof covering", "roof membrane",
                                    "metal roof", "standing seam", "tpo", "epdm", "shingles", "built-up roof",
                                    "roofing system", "roof material", "membrane")),
    "roof_insulation": ("roof", False, ("roof insulation", "insulation", "polyiso", "tapered insulation",
                                        "r-value", "roof r-value")),
    "roof_underlayment": ("roof", False, ("underlayment", "roof underlayment", "ice and water shield", "felt",
                                          "ice & water", "synthetic underlayment", "roof deck", "cover board")),
    # project identity printed on the sheets (title blocks, cover, code data): every occurrence kept, differences raised
    "project_name": ("identity", False, ("project name", "name of the project", "project title", "what project",
                                         "project called")),
    "project_address": ("identity", False, ("address", "project address", "site address", "location",
                                            "where is the project", "street address", "project location")),
    "owner": ("identity", False, ("owner", "client", "who is the owner", "building owner", "owner name")),
    # the agency that manages or funds the project for the owner, and the project / job number, as the title block prints
    "managing_agency": ("identity", False, ("managed by", "managing agency", "funding agency", "program manager",
                                            "administered by", "funded by", "agency", "project management agency")),
    "project_number": ("identity", False, ("project number", "project no", "project #", "job number", "job no",
                                           "commission number", "contract number", "bid number", "solicitation number")),
    # bid alternates (add / deduct) printed in notes or schedules: kept beside the base bid, never resolved here
    "alternate": ("scope", False, ("alternate", "alternates", "add alternate", "deduct alternate", "bid alternate",
                                   "base bid", "alt", "option")),
    # code analysis heights and stories as the analysis prints them: allowable beside actual (facts_readers.py)
    "allowable_height": ("code", False, ("allowable height", "allowable building height", "maximum height",
                                         "height allowed", "permitted height", "allowable vs actual height")),
    "allowable_stories": ("code", False, ("allowable stories", "allowable number of stories", "stories allowed",
                                          "maximum stories", "permitted stories")),
    # every row of a criteria block or code table under its heading, as printed (facts_readers.py)
    "code_analysis": ("code", False, ("code analysis", "code summary", "code table", "code data", "code review",
                                      "building code analysis", "code information")),
    "fire_protection_criteria": ("fire_protection", False, ("fire protection design criteria", "fire protection criteria",
                                                            "sprinkler design criteria", "sprinkler criteria",
                                                            "fire sprinkler criteria", "hydraulic design", "flow test",
                                                            "water supply", "duration of supply", "orifice",
                                                            "fire protection design", "sprinkler design",
                                                            "design criteria")),
    "concrete_cover": ("structural", False, ("concrete cover", "clear cover", "rebar cover", "reinforcing cover",
                                             "cover over reinforcing", "cast against earth", "exposed to earth",
                                             "not exposed to earth", "minimum cover", "cover to reinforcing")),
    "criteria_table": ("criteria", False, ("design criteria", "design data", "design parameters", "criteria table",
                                           "criteria")),
    # elevations and datums: absolute (survey / civil), reference (the drawings' datum) and relative level markers
    "elevation": ("elevation", False, ("elevation", "elevations", "finished floor elevation", "finish floor elevation",
                                       "floor elevation", "ffe", "f.f.e.", "datum", "reference datum", "benchmark",
                                       "bench mark", "top of slab", "top of steel", "top of footing", "top of parapet",
                                       "top of wall", "top of deck", "bearing elevation", "level elevation",
                                       "level marker", "t.o. slab", "t.o. steel", "t.o. parapet", "spot elevation",
                                       "how high is the level", "lab level")),
    # referenced documents and consultants: every printed mention (author, date, report number), differences raised
    "referenced_document": ("references", False, ("geotechnical report", "geotechnical", "geotech", "soils report",
                                                  "soil report", "soils engineer", "geotechnical engineer", "survey",
                                                  "surveyor", "land survey", "testing agency", "testing laboratory",
                                                  "special inspections", "special inspection", "special inspector",
                                                  "subsurface investigation", "referenced documents", "consultants",
                                                  "consultant", "hazmat consultant", "project team", "design team",
                                                  "who prepared the survey", "who prepared the geotechnical report")),
    # assembly components as each discipline names them: the same component named differently is a conflict
    "wall_sheathing": ("assembly", False, ("wall sheathing", "sheathing", "exterior sheathing", "gypsum sheathing",
                                           "plywood sheathing", "osb")),
    "roof_deck": ("assembly", False, ("roof deck", "roof decking", "roof sheathing", "metal deck", "steel deck",
                                      "deck type", "decking")),
    "insulation": ("assembly", False, ("insulation", "wall insulation", "batt insulation", "rigid insulation",
                                       "continuous insulation", "under slab insulation", "perimeter insulation",
                                       "r-value")),
    "vapor_retarder": ("assembly", False, ("vapor retarder", "vapor barrier", "vapour barrier", "vapor retarders",
                                           "under slab vapor", "poly vapor barrier")),
    "slab": ("assembly", False, ("slab", "slab thickness", "slab on grade", "slab-on-grade", "slab reinforcement",
                                 "slab reinforcing", "thickness of the slab", "concrete slab")),
    "general_information": ("general_info", False, ("general information", "project information", "notifications",
                                                     "notification", "project team", "hazardous materials", "hazmat",
                                                     "asbestos", "lead paint", "lead-based paint", "project description",
                                                     "special conditions", "general conditions")),
    "facility_classification": ("general_info", False, ("child occupied facility", "child-occupied facility",
                                                         "facility classification", "classified as", "facility type",
                                                         "what kind of facility")),
    "spec_reference": ("general_info", False, ("specification divisions", "spec divisions", "division 0", "division 1",
                                                "specification sections referenced", "refer to specification")),
    "foundation_design": ("structural", False, ("foundation design", "foundation design values", "geotechnical design",
                                                "geotechnical design values", "geotechnical values", "bearing increase",
                                                "short-term increase", "one-third increase", "1/3 increase",
                                                "slab on grade live load", "slab live load", "subgrade modulus",
                                                "modulus of subgrade reaction", "frost depth", "frost line",
                                                "passive pressure", "active pressure", "lateral earth pressure",
                                                "equivalent fluid", "coefficient of friction", "settlement",
                                                "overexcavation", "allowable bearing")),
    "egress_width": ("code", False, ("egress width", "exit width", "egress widths", "required exit width",
                                     "provided exit width", "stair width", "width per occupant")),
    # a note whose requirement depends on a condition, with the rule it cites and the set's facts that decide it
    "code_condition": ("code", False, ("conditional requirement", "code condition", "engineered drawings",
                                       "engineering drawings", "exception", "exemption", "threshold", "conditional note")),
    "studs": ("assembly", False, ("stud gauge", "stud gage", "studs", "metal studs", "stud size", "gauge of the studs",
                                  "steel studs", "framing gauge")),
}
GROUPS = {g: tuple(t for t, (gg, _, _) in TOPICS.items() if gg == g) for g in {v[0] for v in TOPICS.values()}}
GROUP_SYNONYMS = {"code": ("code summary", "code analysis", "code data", "life safety", "building data",
                           "project data", "code information"),
                  "structural": ("structural", "design criteria", "structural design", "structural notes",
                                 "design loads", "loads"),
                  "electrical": ("electrical", "panel", "power"), "fire_protection": ("fire protection", "sprinkler"),
                  "plumbing": ("plumbing",), "site": ("site", "civil"), "landscape": ("landscape",),
                  "scope": ("scope",), "issue": ("issue", "status", "issue status", "revisions", "stamps"),
                  "roof": ("roof", "roofing", "roof facts", "roof assembly", "roof construction"),
                  "identity": ("project identity", "project info", "project information"),
                  "elevation": ("elevations", "datums", "levels and elevations", "floor elevations"),
                  "references": ("referenced documents", "references", "consultants", "reports"),
                  "assembly": ("assemblies", "materials", "assembly materials", "building materials"),
                  "criteria": ("criteria tables",),
                  "general_info": ("general information", "general info", "notifications", "project team")}
# the sheets whose discipline fits a fact group: a fact printed on several sheets cites these first
_GROUP_SHEETS = {"structural": ("structural",), "code": ("general", "architectural", "life_safety"),
                 "scope": ("general", "architectural"), "identity": ("general",), "roof": ("architectural",),
                 "electrical": ("electrical",), "fire_protection": ("fire_protection",), "plumbing": ("plumbing",),
                 "site": ("civil", "general"), "landscape": ("landscape", "civil"),
                 "references": ("structural", "civil", "general"), "assembly": ("architectural", "structural")}
# load topics answer with the block's unlabelled rows and the design standard printed with them
LOAD_TOPICS = ("live_load", "dead_load", "snow_load", "wind", "seismic", "rain_load", "design_load")

# ── numbers, units, values ──────────────────────────────────────────────────

NUM = r"(\d{1,3}(?:,\d{3})+(?:\.\d+)?|\d+(?:\.\d+)?|\.\d+)"
UNIT_RX = {
    "psf": r"P\.?S\.?F\.?|LBS?\.?\s*/\s*(?:SQ\.?\s*FT\.?|S\.?F\.?|FT2|FT²)|#\s*/\s*(?:SF|SQ\.?\s*FT)|POUNDS\s+PER\s+SQUARE\s+FOOT",
    "ksf": r"KSF",
    "psi": r"P\.?S\.?I\.?|LBS?\.?\s*/\s*SQ\.?\s*IN\.?|POUNDS\s+PER\s+SQUARE\s+INCH",
    "ksi": r"KSI",
    "mph": r"M\.?P\.?H\.?|MILES\s+PER\s+HOUR",
    "sf": r"S\.?F\.?|SQ\.?\s*FT\.?|SQUARE\s+FEET|SQUARE\s+FOOT|SQ\.?\s*FEET|GSF|NSF|FT2|FT²",
    "acres": r"ACRES?|AC\.",
    "gpm/sf": r"GPM\s*/\s*(?:SQ\.?\s*FT\.?|S\.?F\.?|FT2|FT²)",
    "gpm": r"GPM",
    "kva": r"KVA", "va": r"VA", "kw": r"KW",
    "a": r"A|AMPS?|AMPERES",
    "kaic": r"K\s*A\.?I\.?C\.?|KAIC",
    "aic": r"A\.?I\.?C\.?",
    "ft": r"FT\.?|FEET|'",
    "min": r"MIN(?:UTES|\.)?",
}
_UNIT_CACHE: dict[tuple, re.Pattern] = {}


def _num(text: str) -> float | None:
    try:
        return float(str(text).replace(",", ""))
    except (TypeError, ValueError):
        return None


def _fmt(n: float) -> str:
    return f"{int(n):,}" if float(n).is_integer() else f"{n:,.4f}".rstrip("0").rstrip(".")


def _measure_rx(units: tuple[str, ...], lead: int) -> re.Pattern:
    key = (units, lead)
    if key not in _UNIT_CACHE:
        alt = "|".join(f"(?P<u_{u.replace('/', '_')}>{UNIT_RX[u]})" for u in units)
        _UNIT_CACHE[key] = re.compile(r"^(?P<lead>[^0-9]{0,%d}?)(?<![\d.])%s\s*(?:%s)(?![A-Z0-9])" % (lead, NUM, alt), re.I)
    return _UNIT_CACHE[key]


def measure(text: str, units: tuple[str, ...], lead: int = 30, default_unit: str = ""):
    """(number, unit, end) of the first `NUM UNIT` in `text` within `lead` non-digit characters, or the bare number
    when the label printed the unit (`TOTAL CONN. LOAD (KVA): 16.55`). An equation's result wins: `(E) 13,110 (N)
    3,863 = 16,157 SF` is 16,157 SF."""
    text = str(text or "")
    eq = re.search(r"=\s*" + NUM + r"\s*(" + "|".join(UNIT_RX[u] for u in units) + r")(?![A-Z0-9])", text[:160], re.I)
    if eq and re.search(r"\d\s*(?:[+x×*/]|\(\w\))", text[:eq.start()]):
        unit = next((u for u in units if re.fullmatch(UNIT_RX[u], eq.group(2), re.I)), units[0])
        return _num(eq.group(1)), unit, eq.end(), "equation"
    m = _measure_rx(units, lead).search(text)
    if m and not re.search(r"[A-Z]{2,}\s*[:=]", m.group("lead"), re.I):
        unit = next(u for u in units if m.group(f"u_{u.replace('/', '_')}"))
        return _num(m.group(2)), unit, m.end(), ""
    lst = re.match(r"^[^0-9]{0,%d}?(?<![\d.])%s((?:\s*(?:,|-|–|\bOR\b|\bAND\b|\bTO\b)\s*%s){1,4})\s*(%s)(?![A-Z0-9])"
                   % (lead, NUM, NUM, "|".join(UNIT_RX[u] for u in units)), text, re.I)
    if lst:
        unit = next((u for u in units if re.fullmatch(UNIT_RX[u], lst.group(3), re.I)), units[0])
        return _num(lst.group(1)), unit, lst.end(), "list:" + " ".join((lst.group(1) + lst.group(2)).split())
    if default_unit:
        m = re.match(r"^[^0-9A-Z]{0,6}" + NUM + r"(?![\d,]|\s*[A-Z%/'\"])", text, re.I)
        if m:
            return _num(m.group(1)), default_unit, m.end(), ""
    return None


# ── page lines ──────────────────────────────────────────────────────────────

class Line:
    __slots__ = ("i", "text", "up", "box", "rot", "below", "above", "right", "left", "sheet")

    def __init__(self, i, text, box, rot, below, sheet):
        self.i, self.text, self.box, self.rot, self.below, self.sheet = i, text, box, rot, below, sheet
        self.up = " ".join(text.upper().split())
        self.above = -1
        self.right = -1
        self.left = -1


def page_lines(page: dict, sheet: str) -> list[Line]:
    """The page's printed lines (plan_index `lines`: text, item cover, the line printed under it) with boxes."""
    items = page.get("items") or []
    spans = page.get("spans") or []
    out = []
    for i, ln in enumerate(page.get("lines") or []):
        if not isinstance(ln, (list, tuple)) or len(ln) < 2 or not str(ln[0]).strip():
            out.append(Line(i, "", None, 0, -1, sheet))
            continue
        cover = [c[0] for c in ln[1] if isinstance(c, (list, tuple)) and c and isinstance(c[0], int) and c[0] < len(items)]
        boxes = [items[c][1:5] for c in cover if len(items[c]) >= 5]
        box = [min(b[0] for b in boxes), min(b[1] for b in boxes), max(b[2] for b in boxes), max(b[3] for b in boxes)] if boxes else None
        rot = 0
        if cover and cover[0] < len(spans) and len(spans[cover[0]]) > 5:
            rot = spans[cover[0]][5] or 0
        below = ln[2] if len(ln) > 2 and isinstance(ln[2], int) else -1
        out.append(Line(i, str(ln[0]), box, rot, below, sheet))
    for ln in out:
        if 0 <= ln.below < len(out) and out[ln.below].above < 0:
            out[ln.below].above = ln.i
    # beside: same baseline, same run direction, nearest to the right (a label's value in the next column)
    rows = sorted((ln for ln in out if ln.box and ln.rot == 0), key=lambda l: (l.box[1] + l.box[3]) / 2)
    for k, ln in enumerate(rows):
        cy, h = (ln.box[1] + ln.box[3]) / 2, ln.box[3] - ln.box[1]
        best, gap_best = None, RIGHT_GAP
        j = k - 1
        while j >= 0 and (rows[j].box[1] + rows[j].box[3]) / 2 > cy - h:
            j -= 1
        for o in rows[max(j, 0):]:
            ocy = (o.box[1] + o.box[3]) / 2
            if ocy > cy + h:
                break
            if o is ln or abs(ocy - cy) > max(h, o.box[3] - o.box[1]) * 0.5:
                continue
            gap = o.box[0] - ln.box[2]
            if -0.002 <= gap < gap_best:
                best, gap_best = o, gap
        if best is not None:
            ln.right = best.i
            if best.left < 0 or (out[best.left].box and out[best.left].box[2] < ln.box[2]):
                best.left = ln.i
    return out


def _union(*boxes):
    boxes = [b for b in boxes if b]
    return [round(min(b[0] for b in boxes), 6), round(min(b[1] for b in boxes), 6), round(max(b[2] for b in boxes), 6),
            round(max(b[3] for b in boxes), 6)] if boxes else None


# ── rules ───────────────────────────────────────────────────────────────────


_HEADING = re.compile(r"^(?:[A-Z0-9]{1,3}[.)]\s+)?[A-Z][A-Z &/,'()-]{2,60}[.:]?$")

# label → value rules: (topic, label regex, value kind, units / options). The value is read after the label on its
# line, else on the line beside it, else on the line under it.
_LABELS: list[tuple[str, re.Pattern, str, dict]] = [
    ("live_load", re.compile(r"\bLIVE\s+LOADS?\b(?!\s+(?:REDUCTION|FACTOR))"), "measure", {"units": ("psf", "ksf")}),
    ("dead_load", re.compile(r"\b(?:SUPERIMPOSED\s+)?DEAD\s+LOADS?\b|\bCOLLATERAL\s+(?:DEAD\s+)?LOADS?\b|\bSELF[- ]WEIGHT\b"),
     "measure", {"units": ("psf", "ksf")}),
    ("snow_load", re.compile(r"\b(?:GROUND|FLAT[- ]ROOF|ROOF|DESIGN|MINIMUM|BALANCED)?\s*SNOW\s+LOADS?\b|\bGROUND\s+SNOW\b|\bP\s*[GFM]\s*(?==)"),
     "measure", {"units": ("psf", "ksf")}),
    ("soil_bearing", re.compile(r"\b(?:ALLOWABLE|NET|PRESUMPTIVE|DESIGN|GROSS)?\s*(?:SOILS?\s+)?BEARING\s+(?:PRESSURE|CAPACITY|VALUE)S?\b"),
     "measure", {"units": ("psf", "ksf"), "lead": 40, "join_below": True}),
    ("concrete_strength", re.compile(r"\bF\s*['’`]\s*C\b|\(F\s*['’`]?\s*C\)|\bCOMPRESSIVE\s+STRENGTH\b|\bCONCRETE\s+STRENGTH\b"),
     "measure", {"units": ("psi", "ksi"), "lead": 40}),
    ("masonry_strength", re.compile(r"\bF\s*['’`]?\s*M\s*=|\bF\s*['’`]\s*M\b"), "measure", {"units": ("psi", "ksi")}),
    ("wind", re.compile(r"\b(?:BASIC|ULTIMATE|NOMINAL|DESIGN)?\s*WIND\s+SPEED\b|\bV\s*\(?ULT\)?\b|\bVULT\b"), "measure",
     {"units": ("mph",)}),
    ("panel_load", re.compile(r"\bTOTAL\s+(?:CONN(?:ECTED)?\.?|DEMAND|EST(?:IMATED)?\.?\s+DEMAND|CALCULATED)?\s*LOAD\b|"
                              r"\bTOTAL\s+(?:EST(?:IMATED)?\.?\s+)?DEMAND\b(?!\s+(?:LOAD|CURRENT))|\bTOTAL\s+(?:CONN\.?\s+)?(?:KVA|VA)\b"),
     "measure", {"units": ("kva", "va", "kw"), "unit_in_label": True}),
    ("panel_load", re.compile(r"\bTOTAL\s+(?:CONN(?:ECTED)?\.?\s+|EST(?:IMATED)?\.?\s+DEMAND\s+)?CURRENT\b"), "measure",
     {"units": ("a",), "unit_in_label": True}),
    ("panel_load", re.compile(r"\bCONNECTED\s+LOAD\b(?!S)|\bDEMAND\s+LOAD\b"), "measure",
     {"units": ("kva", "va", "kw"), "unit_in_label": True, "inline": True}),
    ("panel_rating", re.compile(r"\bBUS\s+RATING\b|\bMCB\s+RATING\b|\bMAIN\s+(?:CIRCUIT\s+)?BREAKER\b|\bMAINS?\s+RATING\b|\bMAIN\s+LUGS?\b|\bA\.?\s?I\.?\s?C\.?\s+RATING\b"),
     "measure", {"units": ("kaic", "a", "aic"), "lead": 12}),
    ("service", re.compile(r"\b(?:ELECTRICAL\s+)?SERVICE\s+(?:SIZE|RATING|ENTRANCE)\b|\bSERVICE\s*:"), "measure",
     {"units": ("a",), "lead": 20}),
    ("sprinkler_density", re.compile(r"\bDESIGN\s+DENSITY\b|\bDENSITY\b"), "measure", {"units": ("gpm/sf",), "lead": 20}),
    ("sprinkler_design_area", re.compile(r"\b(?:HYDRAULIC\s+)?REMOTE\s+AREA\b|\bDESIGN\s+AREA\b"), "measure",
     {"units": ("sf",), "lead": 25}),
    ("sprinkler_coverage", re.compile(r"\bMAX(?:IMUM|\.)?\s+COVERAGE\b|\bCOVERAGE\s*/\s*(?:SPRINKLER|HEAD)\b"), "measure",
     {"units": ("sf",), "lead": 25}),
    ("hose_allowance", re.compile(r"\bHOSE\s+(?:STREAM\s+)?(?:ALLOWANCE|DEMAND)\b"), "measure", {"units": ("gpm",), "lead": 15}),
    ("water_pressure", re.compile(r"\b(?:STATIC|RESIDUAL|AVAILABLE|WATER)\s+PRESSURE\b"), "measure", {"units": ("psi",), "lead": 15}),
    ("occupant_load", re.compile(r"\b(?:TOTAL\s+|BUILDING\s+|DESIGN\s+|CALCULATED\s+)*(?:OCCUPANT|OCCUPANCY|OCC\.?)\s+LOAD\b(?!\s+FACTOR)|\bNUMBER\s+OF\s+OCCUPANTS\b|\bTOTAL\s+OCCUPANTS\b"),
     "count", {}),
    ("stories", re.compile(r"\bNUMBER\s+OF\s+STOR(?:Y|IES)\b|\bSTOR(?:Y|IES)\s*(?:ABOVE\s+GRADE)?\s*:"), "count", {}),
    ("building_height", re.compile(r"\bBUILDING\s+HEIGHT\b|\bHEIGHT\s+(?:ABOVE\s+GRADE|OF\s+BUILDING)\b"), "height", {}),
    ("construction_type", re.compile(r"\bCONSTRUCTION\s+(?:TYPE|CLASSIFICATION|CLASS)\b|\bTYPE\s+OF\s+CONSTRUCTION\b|\bCONST\.?\s+TYPE\b|\bBUILDING\s+TYPE\b"),
     "ctype", {}),
    ("occupancy", re.compile(r"\bOCCUPANCY\s+(?:CLASSIFICATIONS?|GROUPS?|TYPES?)\b|(?<!SEISMIC )\bUSE\s+(?:GROUP|CLASSIFICATION)\b|\bOCCUPANCY\s*(?:\(|:)"),
     "group", {}),
    ("sprinklered", re.compile(r"\bSPRINKLERED\b|\bFIRE\s+SPRINKLERS?\b|\bSPRINKLERS?\s+PROVIDED\b|\bSPRINKLER\s+SYSTEM\b|\bAUTOMATIC\s+SPRINKLERS?\b"),
     "yesno", {}),
    ("risk_category", re.compile(r"\bRISK\s+CATEGORY\b|\bOCCUPANCY\s+CATEGORY\b"), "roman", {"strict": True}),
    # the seismic use group (IBC 2000-2003) a risk category is compared with (facts_readers.equivalence_conflicts)
    ("seismic", re.compile(r"\bSEISMIC\s+USE\s+GROUP\b"), "roman", {"strict": True}),
    ("seismic", re.compile(r"\bSITE\s+CLASS\b|\bSEISMIC\s+DESIGN\s+CATEGORY\b|\bS\s?DS\b|\bS\s?D1\b|\bS\s?S\s*=|\bS\s?1\s*=|\bSEISMIC\s+IMPORTANCE\s+FACTOR\b"),
     "seismic", {"strict": True}),
    ("wind", re.compile(r"\bWIND\s+EXPOSURE(?:\s+CATEGORY)?\b|\bEXPOSURE\s+(?:CATEGORY|CLASSIFICATION)\b|^\W*(?:[A-Z0-9]{1,2}[.)]\s*)?(?:SITE\s+)?EXPOSURE\s*(?=[:=])"),
     "letter_bcd", {"strict": True}),
    ("zoning", re.compile(r"\bZONING(?:\s+(?:DISTRICT|CLASSIFICATION|DESIGNATION))?\s*[:=]"), "text", {"max": 60}),
    ("flood_zone", re.compile(r"\bFLOOD\s+ZONE\b"), "flood", {}),
    ("parking", re.compile(r"\bPARKING\s+(?:SPACES\s+)?(?:REQUIRED|PROVIDED)\b|\b(?:REQUIRED|PROVIDED)\s+PARKING\b|\bPARKING\s+SPACES\b"),
     "count", {}),
    ("landscape", re.compile(r"\b(?:TREES|SHRUBS|CANOPY\s+TREES|STREET\s+TREES)\s+(?:REQUIRED|PROVIDED)\b"), "count", {}),
    ("fire_protection_system", re.compile(r"\bSYSTEM\s+TYPE\b"), "text", {"max": 40, "only_disciplines": ("fire_protection",)}),
    ("egress_width", re.compile(r"\b(?:TOTAL\s+)?(?:EXIT|EGRESS|STAIR(?:WAY)?|CORRIDOR|DOOR)\s+(?:CAPACITY\s+|EXIT\s+)?WIDTH\b"
                                r"(?:\s+(?:REQUIRED|PROVIDED))?|\bWIDTH\s+(?:REQUIRED|PROVIDED)\b"), "width", {}),
]

_GROUP = r"(?:A-?[1-5]|B|E|F-?[12]|H-?[1-5]|I-?[1-4]|M|R-?[1-4]|S-?[12]|U)"
_GROUP_WORD = {"ASSEMBLY": "A", "BUSINESS": "B", "EDUCATIONAL": "E", "FACTORY": "F", "HAZARDOUS": "H",
               "INSTITUTIONAL": "I", "MERCANTILE": "M", "RESIDENTIAL": "R", "STORAGE": "S", "UTILITY": "U"}
_WORDS = "|".join(_GROUP_WORD)


def _norm_group(g: str) -> str:
    g = g.upper().replace("–", "-").replace(" ", "")
    return f"{g[0]}-{g[1:].lstrip('-')}" if len(g) > 1 and g[1:].lstrip("-").isdigit() else g


def _groups_in(text: str) -> list[str]:
    out = []
    for m in re.finditer(r"(?<![A-Z0-9-])(" + _GROUP + r")(?:\s*[-–]\s*(" + _WORDS + r"))?(?=[\s,;.)\"'”/&]|$)", text):
        g = _norm_group(m.group(1))
        if len(g) == 1 and not m.group(2) and text[m.end():m.end() + 1] == ".":
            continue
        if len(g) == 1 and not m.group(2) and not re.search(r"(?:GROUP|OCCUPANCY|USE|CLASSIFICATION)\W*$|,\s*$|^\W*$",
                                                           text[:m.start()]):
            continue        # a lone "B" or "M" is a group only where it is printed as one
        out.append(g)
    for m in re.finditer(r"\b(" + _WORDS + r")\b", text):
        letter = _GROUP_WORD[m.group(1)]
        if letter in ("B", "E", "M", "U") and letter not in out and not any(o.startswith(letter) for o in out):
            out.append(letter)
    return list(dict.fromkeys(out))


# ── areas ───────────────────────────────────────────────────────────────────


# ── issue status ────────────────────────────────────────────────────────────

_MONTHS = {m: i + 1 for i, m in enumerate(("JAN", "FEB", "MAR", "APR", "MAY", "JUN", "JUL", "AUG", "SEP", "OCT", "NOV", "DEC"))}
_DATE = re.compile(r"(?<![\d.])(?:(?P<y1>(?:19|20)\d\d)[./-](?P<m1>\d{1,2})[./-](?P<d1>\d{1,2})|"
                   r"(?P<m2>\d{1,2})[./-](?P<d2>\d{1,2})[./-](?P<y2>(?:19|20)?\d\d)|"
                   r"(?P<mn>JAN|FEB|MAR|APR|MAY|JUN|JUL|AUG|SEPT?|OCT|NOV|DEC)[A-Z]*\.?\s+(?P<d3>\d{1,2}),?\s+(?P<y3>(?:19|20)\d\d)|"
                   r"(?P<d4>\d{1,2})\s+(?P<mn4>JAN|FEB|MAR|APR|MAY|JUN|JUL|AUG|SEPT?|OCT|NOV|DEC)[A-Z]*\.?\s+(?P<y4>(?:19|20)\d\d))(?![\d.])")


# ── one sheet ───────────────────────────────────────────────────────────────


def sheet_levels(text: str) -> list[str]:
    from .sheets import levels
    return levels(text)


# ── design criteria blocks ──────────────────────────────────────────────────
# A structural design criteria block prints a heading per load ("SNOW LOADS", "D. WIND:", "2ND FLOOR DEAD LOADS",
# "SEISMIC DESIGN DATA") and under it one parameter per line: a label with its value beside it, after a colon or an
# equals sign, or a self-labelled value ("Ce = 1.0"), plus notes ("SNOW DRIFT PER ASCE 7"). Every row is a fact
# (the factors, the totals and the notes included), qualified by its heading and label.

_GENERIC_HEAD = re.compile(r"^(?:STRUCTURAL\s+)?DESIGN\s+(?:CRITERIA|LOADS?|DATA|PARAMETERS|INFORMATION)$|^(?:GRAVITY|FLOOR)\s+"
                           r"LOADS?$|^(?:STRUCTURAL\s+)?LOADS?\s+(?:DATA|CRITERIA)$|^STRUCTURAL\s+DESIGN(?:\s+CRITERIA)?$")


# ── roofs ───────────────────────────────────────────────────────────────────
# The roof's system, slope, insulation and underlayment as roof plans, sections, roof details, notes and sheet specs
# print them. Read only on architectural / general / structural sheets (a duct's "standing seam elbow", a drain line's
# "1/4"/FT slope" and a floor's "underlayment" are not the roof) and only in a roof context (ROOF on the line or the
# lines beside it, or a roof sheet), each value once per sheet with its quote.


# ── project identity, alternates ────────────────────────────────────────────


_ALTERNATE = re.compile(r"^\W*(?:\(?[0-9A-Z]{1,3}[.)]\s*)?(?:(?P<sign>ADD|DEDUCT|ADDITIVE|DEDUCTIVE|BID|OWNER)\s+)?ALT(?:ERNATE|\.)?\s*"
                        r"(?:NO\.?|#|NUMBER)?\s*(?P<n>[0-9]{1,2}[A-Z]?|[A-Z](?![A-Z]))\b\s*[:\-–.]?\s*(?P<desc>.*)$")
_BULLET = re.compile(r"^\s*(?:[-•·*>–—]|\(?\d{1,2}[.)]|\(?[A-Za-z][.)])\s+(?P<text>.+)$")
_QTY_UNITS = (r"S\.?F\.?|SQ\.?\s*FT\.?|SQUARE\s+FEET|L\.?F\.?|LIN(?:EAR)?\.?\s*FT\.?|LINEAR\s+FEET|S\.?Y\.?|SQ\.?\s*YDS?\.?|"
              r"C\.?Y\.?|CU\.?\s*YDS?\.?|SQUARES?|SQS?|EA\.?|EACH|LS|L\.S\.|ALLOW(?:ANCE)?")
# (a weight, gallons or tons is a product's rating as often as a quantity: "30 LB. FELT", "50 GAL WATER HEATER")
_QTY = re.compile(r"(?<![\w/.-])(?P<n>\d{1,3}(?:,\d{3})+(?:\.\d+)?|\d+(?:\.\d+)?)\s*(?P<u>" + _QTY_UNITS + r")(?![A-Z0-9])")


_DESC_COL = re.compile(r"\bDESCRIPTION\b|\bSCOPE\b|\bWORK\b|\bITEM\b")
_QTY_HEAD = re.compile(r"^\W*(?:QTY|QUANTITY|QUAN\.?)\W*$")


# ── tables ──────────────────────────────────────────────────────────────────


# ── printed marks (tag occurrences per sheet, for counts) ───────────────────
# Every mark-shaped token a sheet prints (WC-1, FD—1, L-1, A1, UR-1, EF-2), with its box and where it sits: a plan tag
# (""), a cell of a vector-grid table ("t": a schedule row, not a plan instance), or a word in a sentence ("s": a note
# that names the mark). count_facts counts the plain tags of the sheet asked, drops the ones inside the record's
# schedule / legend / note boxes on that sheet, and checks the result against the schedule's quantity column.
_MARK_TOKEN = re.compile(r"(?<![A-Z0-9])([A-Z]{1,12}\s?[-—–.]?\s?\d{1,3}[A-Z]{0,3})(?![A-Z0-9])")
MAX_MARK_BOXES = 200


def printed_marks(lines: list) -> dict:
    """{canonical token: {"p": printed, "at": [[x0, y0, x1, y1, flag], ...]}} for one sheet's lines (see above). A tag
    split over two items ("L-" and "1" beside it) is read as one; a prefix printed with no number after it ("L-": the
    digit drawn as linework) is kept under "~L" so a count can say it is there but unread."""
    out: dict = {}
    by_i = {ln.i: ln for ln in lines if ln.box}
    used = set()

    def put(key, printed, box, flag):
        slot = out.setdefault(key, {"p": printed, "at": []})
        if len(slot["at"]) < MAX_MARK_BOXES:
            slot["at"].append([round(x, 4) for x in box] + [flag])
    for ln in lines:
        if not ln.box or ln.i in used:
            continue
        text, box = ln.up, ln.box
        if re.search(r"[A-Z][-—–]$", text) and ln.right in by_i and re.fullmatch(r"\d{1,3}[A-Z]{0,2}", by_i[ln.right].up) \
                and by_i[ln.right].box[0] - box[2] < 0.01:
            r = by_i[ln.right]
            text, box = text + r.up, _union(box, r.box)
            used.add(r.i)
        if re.fullmatch(r"[A-Z]{1,5}[-—–]?", text):
            # a tag bubble stacks its prefix over its number ("EUH" above "7"): the number line directly beneath it,
            # about centred under it, within two line heights, is the same tag
            below = _stacked_number(ln, lines, used)
            if below is not None:
                text, box = text.rstrip("-—–") + "-" + below.up, _union(box, below.box)
                used.add(below.i)
        words = len(text.split())
        flag = "s" if words > 5 else ""
        dangling = re.fullmatch(r"\W*([A-Z]{1,5})\s?[-—–]\W*", text)
        if dangling:
            put("~" + dangling.group(1), text.strip(), box, flag)
            continue
        for m in _MARK_TOKEN.finditer(text):
            tok = m.group(1)
            if not re.search(r"[-—–.]|\d[A-Z]?$", tok):
                continue
            key = canonical(tok)
            if len(key) < 2 or key.isdigit():
                continue
            put(key, " ".join(tok.split()), _token_box(box, text, m.start(1), m.end(1)), flag)
    return out


def _stacked_number(ln, lines: list, used: set):
    """The number printed directly beneath a prefix-only line (a stacked tag bubble), or None. Boxes are page
    fractions with y growing downward."""
    x0, y0, x1, y1 = ln.box
    h = max(y1 - y0, 1e-4)
    cx = (x0 + x1) / 2
    best = None
    for other in lines:
        if not other.box or other.i in used or other is ln or not re.fullmatch(r"\d{1,3}[A-Z]?", other.up):
            continue
        ox0, oy0, ox1, oy1 = other.box
        dy = oy0 - y1
        if -0.3 * h <= dy <= 2.0 * h and abs((ox0 + ox1) / 2 - cx) <= max(x1 - x0, 2 * h):
            if best is None or dy < best[0]:
                best = (dy, other)
    return best[1] if best else None


def _token_box(box, text: str, start: int, end: int):
    """A token's share of its line's box, by character position (three tags printed on one line are three boxes)."""
    n = max(len(text), 1)
    if start == 0 and end >= n:
        return box
    x0, y0, x1, y1 = box
    if x1 - x0 >= y1 - y0:
        w = x1 - x0
        return [x0 + w * start / n, y0, x0 + w * end / n, y1]
    h = y1 - y0
    return [x0, y0 + h * start / n, x1, y0 + h * end / n]


# ── the set ─────────────────────────────────────────────────────────────────

def _dedupe(facts: list[dict]) -> list[dict]:
    out, index = [], defaultdict(list)
    for f in facts:
        if f["via"] in ("criteria_table", "elevation", "reference", "assembly", "general_info", "foundation", "conditional"):
            out.append(f)       # these readers keep one fact per printed row / marker themselves
            continue
        key = (f["topic"], canonical(f["value"]), f["unit"], f["sheet_id"])
        prior = next((p for p in index[key] if _near(p["bbox_norm"], f["bbox_norm"], 0.001)
                      or p["quote"] == f["quote"] and _near(p["bbox_norm"], f["bbox_norm"])), None)
        if prior is not None:
            if prior["via"] == "criteria":
                continue        # a criteria row keeps its heading and label as read
            if len(f["qualifier"]) > len(prior["qualifier"]) and f["via"] == "table" or prior["via"] != "table" and len(f["qualifier"]) > len(prior["qualifier"]):
                prior.update({k: f[k] for k in ("qualifier", "via", "quote")})
            continue
        index[key].append(f)
        out.append(f)
    return out


def _near(a, b, pad=0.02) -> bool:
    if not a or not b:
        return False
    return a[0] - pad < b[2] and b[0] - pad < a[2] and a[1] - pad < b[3] and b[1] - pad < a[3]


_KEY_WORDS = r"TOTAL|EXISTING|NEW|ADDITION|ALTERED|ASSEMBLY|BUSINESS|EDUCATIONAL|MERCANTILE|STORAGE|RESIDENTIAL|FACTORY"
_AREA_KEYS = re.compile(r"\b(" + _KEY_WORDS + r")\b")
_QUAL_KEYS = re.compile(r"\b(" + _KEY_WORDS + r"|GROSS|NET|ROOF|FLOOR|CORRIDORS?|STAIRS?|LOBB(?:Y|IES)|EXTERIOR|INTERIOR|"
                        r"FOOTINGS?|SLABS?|WALLS?|COLUMNS?|BEAMS?|PIERS?|FOUNDATIONS?|PG|PF|PM|GROUND\s+SNOW|FLAT\s+ROOF|"
                        r"MINIMUM|SDS|SD1|SS|S1|SITE\s+CLASS|SEISMIC\s+DESIGN\s+CATEGORY|EXPOSURE|WIND\s+SPEED|PANEL\s+[A-Z0-9().-]+|"
                        r"CONN(?:ECTED)?\.?\s+LOAD|DEMAND|CURRENT|BUS\s+RATING|MCB|A\.I\.C\.|LIGHT\s+HAZARD|ORDINARY\s+HAZARD)\b")
# NFPA 220 construction types and the IBC types they correspond to (NFPA 220 Table 4.1.1 / IBC 602)
_NFPA_TYPES = {"I(442)": "I-A", "I(332)": "I-B", "II(222)": "II-A", "II(111)": "II-A", "II(000)": "II-B", "III(211)": "III-A",
               "III(200)": "III-B", "IV(2HH)": "IV-HT", "V(111)": "V-A", "V(000)": "V-B"}
_AREA_TOPICS = {"building_area", "scope_area", "area_not_in_scope", "allowable_area", "site_area", "area"}
_SKIP_CONFLICT = {"governing_code", "scope_description", "area", "hazard_classification", "occupancy", "design_basis",
                  "design_load", "roof_system", "roof_slope", "roof_insulation", "roof_underlayment", "project_address",
                  "project_name", "owner", "alternate", "rain_load", "allowable_height", "allowable_stories",
                  "code_analysis", "fire_protection_criteria", "concrete_cover", "criteria_table", "elevation",
                  "referenced_document", "general_information", "facility_classification", "spec_reference",
                  "foundation_design", "egress_width", "wall_sheathing", "roof_deck", "insulation", "vapor_retarder", "slab", "studs",
                  "code_condition", "managing_agency", "project_number"}


def qualifier_key(f: dict) -> tuple:
    """What a fact's qualifier says it is about, as a set of key words (TOTAL, EXISTING, L2, PANEL B, PF …)."""
    from .sheets import levels
    q = f"{f['qualifier']}".upper()
    rx = _AREA_KEYS if f["topic"] in _AREA_TOPICS else _QUAL_KEYS
    keys = {" ".join(k.split()) for k in rx.findall(q)}
    keys = {k[:-1] if k.endswith("S") and k not in ("STAIRS", "SS") else k for k in keys}
    keys |= set(levels(q))
    if "(SUM)" in q and f["topic"] in _AREA_TOPICS:
        keys.add("TOTAL")
    return tuple(sorted(keys))


def _same_value(topic: str, a: str, b: str) -> bool:
    if canonical(a) == canonical(b):
        return True
    if topic == "construction_type":
        a, b = _NFPA_TYPES.get(a, a), _NFPA_TYPES.get(b, b)
        return a == b or a.startswith(b) or b.startswith(a)        # "II" printed in a code clause is II-A or II-B
    return False


def _levels(key) -> set:
    return {k for k in key if re.fullmatch(r"L\d+|B\d|MEZZ|PH|ROOF", k)}


def conflicts(facts: list[dict], discipline_of: dict | None = None) -> list[dict]:
    """The same topic printed with different values under a compatible qualifier: a single-valued topic (construction
    type, sprinklered, soil bearing) whenever its values differ; a multi-valued one (an area, a load, a strength) when
    two sheets print different values for the same qualifier (TOTAL building area 75,479 SF vs 75,026 SF)."""
    out = []
    by_topic = defaultdict(list)
    for f in facts:
        if f["group"] != "issue" and f["topic"] not in _SKIP_CONFLICT:
            by_topic[f["topic"]].append(f)
    for topic, rows in by_topic.items():
        single = TOPICS[topic][1]
        keyed = [(qualifier_key(f), f) for f in rows]
        clusters = []
        for i, (ka, fa) in enumerate(keyed):
            for kb, fb in keyed[i + 1:]:
                if _same_value(topic, fa["value"], fb["value"]) and fa["unit"] == fb["unit"]:
                    continue
                if fa["unit"] != fb["unit"] and fa["unit"] and fb["unit"]:
                    continue        # amps vs kVA: two different quantities
                sa, sb = set(ka), set(kb)
                if _levels(sa) != _levels(sb):
                    continue
                if single:
                    ok = sa == sb or not sa or not sb or sa <= sb or sb <= sa
                else:
                    ok = bool(sa) and bool(sb) and (sa <= sb or sb <= sa) and fa["sheet_id"] != fb["sheet_id"]
                    if ok and topic in _AREA_TOPICS:
                        ok = "TOTAL" in sa and "TOTAL" in sb or sa == sb
                if ok:
                    clusters.append((fa, fb, sa | sb))
        seen = {}
        for fa, fb, key in clusters:
            ident = (topic, " ".join(sorted(key)) if not single else "")
            entry = seen.setdefault(ident, {"facts": [], "key": key})
            for f in (fa, fb):
                if f not in entry["facts"]:
                    entry["facts"].append(f)
        for (topic_, key), entry in seen.items():
            by_value = {}
            for v in entry["facts"]:
                by_value.setdefault((canonical(_NFPA_TYPES.get(v["value"], v["value"])), v["unit"]), v)
            if len(by_value) < 2:
                continue
            out.append({"id": "fcf_" + digest([topic, sorted(by_value), key]), "topic": topic,
                        "key": " ".join(sorted(entry["key"])) or "(unqualified)",
                        "values": [{k: v[k] for k in ("value", "unit", "qualifier", "sheet_id", "sheet_no", "bbox_norm", "quote")}
                                   for v in by_value.values()][:8],
                        "why": f"{topic.replace('_', ' ')} printed with {len(by_value)} different values"})
    out.extend(_occupancy_conflicts(facts))
    out.extend(_panel_conflicts(facts))
    out.extend(_identity_conflicts(facts))
    from . import facts_readers as FR
    out.extend(FR.reference_conflicts(facts))
    out.extend(FR.assembly_conflicts(facts, discipline_of))
    out.extend(FR.equivalence_conflicts(facts))
    out.extend(FR.sprinkler_allowance_conflicts(facts))
    out.extend(FR.occupancy_use_conflicts(facts))
    return out


def _occupancy_conflicts(facts: list[dict]) -> list[dict]:
    """The groups an occupancy classification statement declares vs the groups the set's own calculations name."""
    occ = [f for f in facts if f["topic"] == "occupancy"]
    declared = {f["value"] for f in occ if f.get("declared")}
    if not declared:
        return []
    named = {}
    for f in occ:
        if not f.get("declared"):
            named.setdefault(f["value"], f)
    for f in facts:
        if f["topic"] == "occupant_load":
            for g in _groups_in(f["qualifier"].upper()):
                named.setdefault(g, f)
    # a bare letter (A for ASSEMBLY) is covered by any declared sub-group of it (A-3)
    extra = {g: f for g, f in named.items() if g not in declared and not (len(g) == 1 and any(d.startswith(g) for d in declared))}
    if not extra:
        return []
    cols = ("unit", "qualifier", "sheet_id", "sheet_no", "bbox_norm", "quote")
    values = [{"value": f["value"], **{k: f[k] for k in cols}} for f in occ if f.get("declared")][:3]
    values += [{"value": g, **{k: f[k] for k in cols}} for g, f in list(extra.items())[:5]]
    return [{"id": "fcf_" + digest(["occupancy", sorted(declared), sorted(extra)]), "topic": "occupancy",
             "key": "declared vs named", "values": values,
             "why": f"the occupancy classification declares {', '.join(sorted(declared))} but the set also names "
                    f"{', '.join(sorted(extra))}"}]


def _identity_conflicts(facts: list[dict]) -> list[dict]:
    """One project printed with two identities: labelled project names / addresses / owners that differ, and printed
    street addresses that share a street but not a number (or a number but not a street) on different sheets. Office
    addresses of the design team differ from the site by street and number both, so they are listed, never conflicts."""
    out = []
    cols = ("value", "unit", "qualifier", "sheet_id", "sheet_no", "bbox_norm", "quote")
    for topic in ("project_name", "owner", "project_address"):
        labelled = {}
        for f in facts:
            if f["topic"] == topic and f["qualifier"].startswith("labelled"):
                labelled.setdefault(canonical(f["value"]), f)
        if len(labelled) > 1:
            vals = list(labelled.values())[:6]
            out.append({"id": "fcf_" + digest([topic, sorted(labelled)]), "topic": topic, "key": "labelled",
                        "values": [{k: v[k] for k in cols} for v in vals],
                        "why": f"the sheets label the {topic.replace('_', ' ')} {len(labelled)} different ways"})
    streets = defaultdict(dict)
    for f in facts:
        if f["topic"] != "project_address" or not f.get("street_key"):
            continue
        m = re.match(r"^(\d+)(.*)$", f["street_key"])
        if m:
            streets[m.group(2)].setdefault(m.group(1), f)
    for street, by_num in streets.items():
        # one street, numbers one keystroke apart (3410 / 3401 / 3140 K ST): the same address printed two ways. Two
        # offices on one long street (1008 / 1109 W MAIN) are two addresses, never a conflict.
        nums = sorted(by_num)
        typo = {a for a in nums for b in nums if a != b and (sorted(a) == sorted(b) or len(a) == len(b)
                                                          and sum(x != y for x, y in zip(a, b)) == 1)}
        by_num = {n: f for n, f in by_num.items() if n in typo}
        if len(by_num) > 1 and len({f["sheet_id"] for f in by_num.values()}) > 1:
            out.append({"id": "fcf_" + digest(["project_address", street, sorted(by_num)]), "topic": "project_address",
                        "key": "street number", "values": [{k: v[k] for k in cols} for v in list(by_num.values())[:6]],
                        "why": "one street printed with different numbers on different sheets"})
    return out


def _panel_conflicts(facts: list[dict]) -> list[dict]:
    """A panel's printed total current far above its own bus rating: the schedule's totals cannot both be right."""
    out = []
    panels = defaultdict(dict)
    for f in facts:
        m = re.match(r"^PANEL ([A-Z0-9().-]+):", f["qualifier"].upper())
        if not m or f["number"] is None:
            continue
        q = f["qualifier"].upper()
        if f["topic"] == "panel_rating" and f["unit"] == "a" and re.search(r"\bBUS\b|\bMCB\b|\bMAIN", q):
            panels[(f["sheet_id"], m.group(1))].setdefault("rating", f)
        elif f["topic"] == "panel_load" and f["unit"] == "a" and "CONN" in q:
            panels[(f["sheet_id"], m.group(1))].setdefault("current", f)
    for (sheet, name), got in panels.items():
        r, c = got.get("rating"), got.get("current")
        if r and c and c["number"] > 1.25 * r["number"] and r["number"] > 0:
            out.append({"id": "fcf_" + digest(["panel_load", sheet, name]), "topic": "panel_load", "key": f"panel {name}",
                        "values": [{k: x[k] for k in ("value", "unit", "qualifier", "sheet_id", "sheet_no", "bbox_norm", "quote")}
                                   for x in (c, r)],
                        "why": f"panel {name}'s printed connected current ({c['value']} A) is "
                               f"{c['number'] / r['number']:.0f}x its rating ({r['value']} A): a schedule total is in error"})
    return out


def _inside(box, region, pad=0.002) -> bool:
    return bool(box and region) and region[0] - pad <= box[0] and region[1] - pad <= box[1] \
        and box[2] <= region[2] + pad and box[3] <= region[3] + pad


# ── the composite ───────────────────────────────────────────────────────────

# a question about a bid alternate: "alternate 2", "alt #3", "alt. B", "add / deduct / bid alternate(s)", "the alternates"
ALT_ASK = re.compile(r"\balt(?:ernate)?s?\b\.?\s*(?:no\.?|#|number)?\s*(?:\d{1,2}[a-z]?|[a-h])\b|"
                     r"\b(?:add|deduct|additive|deductive|bid|owner)\s+alt(?:ernate)?s?\b|\balternates\b|"
                     r"\b(?:in|of|for|under)\s+(?:the\s+)?alternate\b|\balternate\s+(?:bid|scope|work|price|pricing)\b|"
                     r"\b(?:an?|any|the)\s+alternates?\b(?!\s+(?:products?|manufacturers?|materials?|methods?|means|rout\w*|"
                     r"fasten\w*|suppliers?|sources?|power|access|equals?|to\b))", re.I)
ALT_NUMBER = re.compile(r"\balt(?:ernate)?\b\.?\s*(?:no\.?|#|number)?\s*(\d{1,2}[a-z]?|[a-h])\b", re.I)


_DISCIPLINE_ASK = [
    ("fire_protection", re.compile(r"\bfire\s+(?:protection|suppression|sprinklers?)\b|\bsprinkler(?:s|ed)?\b|\bstandpipes?\b|"
                                   r"\bhydraulic\s+(?:design|calc\w*|remote)\b|\bflow\s+test\b|\bfp\s+(?:criteria|design)\b")),
    ("plumbing", re.compile(r"\bplumbing\b|\bdomestic\s+water\b")),
    ("electrical", re.compile(r"\belectrical\b")),
]
_CRITERIA_ASK = re.compile(r"\bcriteria\b|\bdesign\s+(?:data|basis|parameters|information)\b|\bdesign\b|\bdata\b|"
                           r"\bparameters\b|\brequirements\b")


def _criteria_first(group: str) -> list[str]:
    """A discipline's topics with its criteria-block rows first (they carry every printed row and its heading)."""
    topics = list(GROUPS.get(group, ()))
    return sorted(topics, key=lambda t: 0 if t.endswith("_criteria") else 1)


def match_topics(query: str) -> list[str]:
    """Topics a caller's name, synonym, group or free text names, best first."""
    q = " ".join(str(query or "").lower().replace("_", " ").split())
    if not q:
        return []
    if q.replace(" ", "_") in TOPICS:
        return [q.replace(" ", "_")]
    if ALT_ASK.search(q):
        # "what's in alternate 2 per the bid documents": the alternate, never the set's issue status or bid package
        return ["alternate"]
    for g, topics in GROUPS.items():
        if q == g.replace("_", " ") or q in GROUP_SYNONYMS.get(g, ()):
            return list(topics)
    # a discipline named outright ("the fire protection design criteria", "plumbing design data"): that discipline's
    # facts only, never another discipline's criteria (a wind speed is no sprinkler criterion)
    named = [g for g, rx in _DISCIPLINE_ASK if rx.search(q)]
    if named and _CRITERIA_ASK.search(q) and not re.search(r"\b(?:wind|snow|seismic|live|dead|rain)\b", q):
        return [t for g in named for t in _criteria_first(g)]
    words = set(re.findall(r"[a-z0-9']+", q))
    scored = []
    for topic, (group, _, syns) in TOPICS.items():
        score = 0
        for s in (topic.replace("_", " "), *syns):
            if re.search(r"(?<![a-z0-9])" + re.escape(s) + r"(?:s|es)?(?![a-z0-9])", q):
                score = max(score, 3 + len(s.split()))
            elif set(s.split()) <= words:
                score = max(score, 2)
        if score:
            scored.append((score, topic))
    if not scored:
        for g, syns in GROUP_SYNONYMS.items():
            if any(re.search(r"(?<![a-z])" + re.escape(s) + r"(?![a-z])", q) for s in syns):
                return list(GROUPS[g])
        return []
    if any(t in ("snow_load", "wind", "seismic", "rain_load", "dead_load", "live_load") and sc >= 4 for sc, t in scored):
        # "the wind design criteria": the load named, not every row "design criteria" also names
        scored = [(sc, t) for sc, t in scored if t not in ("design_load", "criteria_table")
                  and (t != "fire_protection_criteria" or named)]
    if named:
        kept = [(sc, t) for sc, t in scored if TOPICS[t][0] != "structural" or "structural" in named]
        scored = kept or [(2, t) for g in named for t in _criteria_first(g)]
    best = max(s for s, _ in scored)
    # a phrase named outright ("snow load", "roof dead load") wins over a topic one bare word matched ("loads", "roof")
    floor = best if best >= 5 else max(2, best - 1)
    out = [t for s, t in sorted(scored, key=lambda x: -x[0]) if s >= floor]
    if out and out[0] == "code_analysis":
        out = ["code_analysis"] + [t for t in GROUPS["code"] if t != "code_analysis"]
    # an allowable value answers beside the actual one the analysis prints with it, and its code table rows
    for allowed, actual in (("allowable_height", "building_height"), ("allowable_stories", "stories"),
                            ("allowable_area", "building_area"), ("soil_bearing", "foundation_design"),
                            ("foundation_design", "soil_bearing"), ("owner", "managing_agency"),
                            ("managing_agency", "owner"), ("project_name", "project_number"), ("owner", "project_number")):
        if allowed in out and actual not in out:
            out.append(actual)
        if allowed in out and "code_analysis" not in out and allowed.startswith("allowable"):
            out.append("code_analysis")
    return out


# a fact printed as a note or a scope (an alternate) carries its whole printed text, to be quoted, not paraphrased
_VERBATIM_KEYS = ("text", "quote_verbatim", "description", "scope_items", "alternate", "sign", "role", "occurrences",
                  "elevation_of", "elevation_kind", "doc_kind", "author", "date", "date_printed", "report_no",
                  "source_discipline", "location", "criteria_heading", "condition", "requirement", "rule", "threshold",
                  "deciding", "decided", "deciding_missing", "applies_stated", "edition", "title")


_DISCIPLINE_WORDS = {"FIRE", "PROTECTION", "SPRINKLER", "SPRINKLERS", "SUPPRESSION", "STRUCTURAL", "PLUMBING",
                     "MECHANICAL", "ELECTRICAL", "CIVIL", "ARCHITECTURAL", "CODE", "CODES"}
_ROW_TOPICS = ("criteria_table", "code_analysis", "fire_protection_criteria", "concrete_cover")
_ASK_STOP = {"WHAT", "WHAT'S", "WHATS", "THE", "ARE", "THIS", "THAT", "THESE", "DOES", "DESIGN", "CRITERIA", "PROJECT",
             "BUILDING", "VALUE", "VALUES", "SHOWN", "LIST", "GIVE", "TELL", "ABOUT", "FROM", "WITH", "WHICH", "WHERE",
             "PRINTED", "DRAWINGS", "PLANS", "SHEETS", "SHEET", "REQUIRED", "REQUIREMENTS", "SPECIFIED", "USED", "HAVE",
             "THERE", "THEIR", "THEY", "WILL", "SHOULD", "MUST", "PLEASE", "SHOW", "FIND", "EACH", "EVERY", "TABLE",
             "DATA", "INFORMATION", "INFO", "NOTES", "PER", "SET"}


def project_facts(project_id: str, topic: str, *, project_dir=None, limit: int = 80) -> dict:
    """The record's facts on a topic (by name, synonym, group or free text): {status ok | partial | not_in_record,
    facts[], conflicts[], coverage{sheets_read, kinds}}. Facts are as printed, with sheet, box and quote; a topic's
    differing values come back as conflicts, never resolved here."""
    from . import storage
    from .api import _dir
    record = storage.ensure_or_empty(_dir(project_id, project_dir))
    block = ((record.get("parts") or {}).get("plans") or {}).get("facts") or {}
    all_facts = block.get("facts") or []
    cov = block.get("coverage") or {}
    topics = match_topics(topic)
    words = [w for w in re.findall(r"[A-Z0-9']{3,}", str(topic or "").upper())
             if w not in ("WHAT", "THE", "AND", "FOR", "ARE", "HOW", "DOES", "THIS", "SET", "IS")]
    if re.search(r"\b(?:design|structural)\s+(?:loads?|criteria|data)\b|^\W*loads?\W*$", str(topic or ""), re.I) and \
            set(topics) <= {"live_load", "design_load", "dead_load"} and \
            not re.search(r"\b(?:wind|snow|seismic|earthquake|rain|dead|live)\b", str(topic or ""), re.I):
        topics = list(LOAD_TOPICS) + ["design_basis"]       # "the design loads": every load block, as printed
    if topics:
        hits = [f for f in all_facts if f["topic"] in topics]
        # a level or qualifier the question names narrows within the topics ("second floor occupant load")
        from .sheets import levels
        lv = set(levels(str(topic or "")))
        if lv and not set(topics) & {"elevation"}:     # an elevation question keeps every level's marker
            narrowed = [f for f in hits if lv & set(levels(f["qualifier"] + " " + f["quote"]))]
            hits = narrowed or hits
    else:
        hits = [f for f in all_facts if words and sum(w in (f["qualifier"] + " " + f["quote"]).upper() for w in words) >= max(1, len(words) // 2)]
    rank: dict = {}
    if topics:
        # a criteria / code table row that prints what was asked ("BASIC WIND SPEED" for the wind speed) joins the
        # topic's facts, whatever block it was printed in; a discipline the question names keeps to its own sheets
        asked = [w for w in re.findall(r"[A-Z0-9']{4,}", str(topic or "").upper()) if w not in _ASK_STOP]
        groups = {TOPICS[t][0] for t in topics if t in TOPICS}
        if asked and groups & {"structural", "code", "fire_protection", "criteria", "plumbing", "electrical", "site"}:
            hit_ids = {id(f) for f in hits}
            for f in all_facts:
                if f["topic"] not in _ROW_TOPICS or f["topic"] in topics or id(f) in hit_ids:
                    continue
                if f["topic"] == "fire_protection_criteria" and "fire_protection" not in groups:
                    continue
                text = (f["qualifier"] + " " + str(f.get("text") or "")).upper()
                if sum(1 for w in asked if re.search(r"\b" + re.escape(w.rstrip("S")), text)) >= max(1, (len(asked) + 1) // 2):
                    hits.append(f)
            for f in hits:
                if f["topic"] in _ROW_TOPICS:
                    text = (f["qualifier"] + " " + str(f.get("text") or "")).upper()
                    rank[id(f)] = -sum(1 for w in asked if w not in _DISCIPLINE_WORDS
                                       and re.search(r"\b" + re.escape(w.rstrip("S")), text))
    if "code_analysis" in topics and len(topics) > 1:
        # the code table's rows that print what was asked (HEIGHT, STORIES, AREA), never the whole table
        keys = [k for k, rx in (("HEIGHT", r"\bheights?\b|\btall\b"), ("STOR", r"\bstor(?:y|ies)\b|\bfloors\b"),
                                ("AREA", r"\barea\b|\bsquare\s+f")) if re.search(rx, str(topic or ""), re.I)]
        if keys:
            hits = [f for f in hits if f["topic"] != "code_analysis" or any(k in f["qualifier"].upper() for k in keys)]
    if topics == ["referenced_document"]:
        # the document asked about (a geotechnical report, the survey), the mentions naming an author / date first
        from .facts_readers import _REF_KINDS
        q_up = str(topic or "").upper()
        asked = [k for k, rx in _REF_KINDS if rx.search(q_up)]
        if re.search(r"\bCONSULTANTS?\b|\bPROJECT\s+TEAM\b|\bDESIGN\s+TEAM\b", q_up):
            asked.append("consultant")
        if asked:
            hits = [f for f in hits if f.get("doc_kind") in asked]     # none printed: said so, never another document
        roles = [w for w in re.findall(r"[A-Z]{4,}", q_up) if w not in _ASK_STOP and w not in ("CONSULTANT", "CONSULTANTS", "WHO'S")]
        rank = {id(f): (0 if any(w in str(f.get("consultant_role") or "").upper() for w in roles) else 1,
                        0 if (f.get("author") or f.get("date") or f.get("report_no")) else 1) for f in hits}
        # the alternate the question names (its definition first, then where the plans tag it); every alternate else
        num = ALT_NUMBER.search(str(topic or ""))
        if num:
            named = [f for f in hits if str(f.get("alternate") or "").upper() == num.group(1).upper()]
            hits = named or hits
        else:
            # "is there an alternate for the roofing": the alternates that print the words asked about, first
            stems = [w[:5] for w in re.findall(r"[A-Z]{4,}", str(topic or "").upper())
                     if w not in ("WHAT", "WHICH", "THERE", "ALTERNATE", "ALTERNATES", "INCLUDE", "INCLUDED", "DOES", "THIS",
                                  "THAT", "BID", "DOCUMENTS", "SCOPE", "WORK", "ABOUT", "HAVE", "WITH", "FROM", "INCLUDES")]
            if stems:
                rank = {id(f): 0 if any(s in str(f.get("text") or f.get("value")).upper() for s in stems) else 1
                        for f in hits}
    if topics and set(topics) & set(LOAD_TOPICS):
        # a load answers with its whole criteria block: the unlabelled rows and the standard printed with it (ASCE 7-16,
        # "SNOW DRIFT PER ASCE 7"), never only the first values
        heads = {f.get("criteria_heading") for f in hits if f.get("criteria_heading")}
        extra = [f for f in all_facts if f not in hits and (
            f["topic"] == "design_basis" and (f.get("criteria_heading") in heads or not f.get("criteria_heading")
                                              or _GENERIC_HEAD.match(f.get("criteria_heading") or ""))
            or f["topic"] == "design_load" and (f.get("criteria_heading") in heads or not heads))]
        hits += extra
        # the criteria schedule's own code rows ("CODE | IBC 2018 | WITH MOA LOCAL AMENDMENTS", the existing building's
        # code, the analysis basis): every line of the block an engineer reads with the loads, never only the values
        roots = {str(f["qualifier"]).split(" > ")[0] for f in hits if f["topic"] in _ROW_TOPICS and " > " in str(f["qualifier"])}
        have = {id(f) for f in hits}
        for f in all_facts:
            q = str(f["qualifier"])
            if id(f) not in have and f["topic"] in _ROW_TOPICS and q.split(" > ")[0] in roots and re.search(
                    r"> (?:[^>]*\b(?:CODES?|AMENDMENTS?|DESIGN\s+BASIS|ANALYSIS|EXISTING|STANDARD|IBC|ASCE)\b)", q.upper()):
                hits.append(f)
        topics = topics + [t for t in ("design_load", "design_basis") if t not in topics]
    # a conditional code note on what was asked ("engineered sprinkler drawings", "two exits"): its condition, rule and
    # deciding facts join the answer whatever topic it matched, so the requirement is never stated without its condition
    asked5 = {w[:5] for w in re.findall(r"[A-Z]{4,}", str(topic or "").upper()) if w not in _ASK_STOP
              and w not in ("CODE", "CODES", "NOTE", "NOTES", "SHALL")}
    if asked5:
        have = {id(f) for f in hits}
        for f in all_facts:
            if f["topic"] == "code_condition" and id(f) not in have:
                words5 = {w[:5] for w in re.findall(r"[A-Z]{4,}", str(f.get("text") or f["quote"]).upper())}
                if len(asked5 & words5) >= (2 if len(asked5) >= 2 else 1 if not topics else 99):
                    hits.append(f)
        if "code_condition" not in topics and any(f["topic"] == "code_condition" for f in hits):
            topics = topics + ["code_condition"]
    sheets = {e["key"]: e["facts"] for e in (record.get("entities") or {}).values() if e.get("kind") == "sheet"}

    def fit(f):
        sf = sheets.get(f["sheet_id"]) or {}
        discs = set(sf.get("disciplines") or []) | {sf.get("discipline") or "", (sf.get("resolved") or {}).get("discipline") or ""}
        want = _GROUP_SHEETS.get(f["group"], ())
        titles = " ".join([str(sf.get("title") or ""), *(str(t) for t in sf.get("view_titles") or [])]).upper()
        return (0 if not want or discs & set(want) else 1, 1 if re.search(r"\bDEMO", titles) else 0,
                0 if f["via"] in ("criteria", "table", "label") else 1)
    hits.sort(key=lambda f: (topics.index(f["topic"]) if f["topic"] in topics else 99,
                             0 if f.get("role", "definition") == "definition" else 1, rank.get(id(f), 0), fit(f),
                             f["sheet_no"] or "~"))
    # the same value printed on several sheets: one fact, its primary source the sheet whose discipline fits the fact
    # (structural notes for loads, the code sheet for occupancy), every other sheet that prints it kept
    grouped, order = {}, []
    for f in hits:
        key = (f["topic"], canonical(f["value"]), f["unit"], canonical(f["qualifier"]))
        g = grouped.get(key)
        if g is None:
            grouped[key] = {"fact": f, "also": []}
            order.append(key)
        elif f["sheet_id"] != g["fact"]["sheet_id"] and f["sheet_no"] not in g["also"]:
            g["also"].append(f["sheet_no"] or f["sheet_id"])
    primary = [(grouped[k]["fact"], grouped[k]["also"]) for k in order]
    found_conflicts = [c for c in block.get("conflicts") or [] if c["topic"] in topics or set(c.get("topics") or ()) & set(topics) or
                       (not topics and any(c["topic"] == f["topic"] for f in hits))]
    sheet_count = cov.get("sheets_total") or 0
    text_only = set(cov.get("text_layer_only") or [])
    if not hits:
        status = "not_in_record"
    elif any(f["sheet_id"] in text_only for f in hits):
        status = "partial"          # a fact read where hidden text could not be told from printed text
    else:
        status = "ok"
    out_facts = [{k: f.get(k) for k in ("topic", "value", "unit", "qualifier", "sheet_id", "sheet_no", "bbox_norm", "quote", "via")}
                 | ({"latest": f["latest"]} if "latest" in f else {}) | ({"visibility": f["visibility"]} if "visibility" in f else {})
                 | ({"also_printed_on": also[:12]} if also else {})
                 | {k: f[k] for k in _VERBATIM_KEYS if f.get(k) not in (None, "", [])}
                 for f, also in primary[:limit]]
    if any(f.get("quote_verbatim") for f in out_facts):
        out_extra_verbatim = True
    else:
        out_extra_verbatim = False
    searched = ["every sheet's visible text: label → value statements, design criteria blocks, general notes",
                "vector-grid tabulations on every sheet", "title blocks (issue, revision, stamps, addresses)"]
    out_extra = {}
    if not hits:
        names = ", ".join(t.replace("_", " ") for t in topics) or str(topic)
        inv = ((record.get("parts") or {}).get("plans") or {}).get("inventory") or {}
        where = []
        if any(TOPICS.get(t, ("",))[0] == "roof" for t in topics):
            where = (inv.get("plan_types") or {}).get("roof plan", []) + (inv.get("plan_types") or {}).get("wall sections", [])
        elif any(TOPICS.get(t, ("",))[0] == "structural" for t in topics):
            where = [x["number"] for x in ((inv.get("disciplines") or {}).get("structural") or {}).get("sheets", [])]
        else:
            pt, discs = inv.get("plan_types") or {}, inv.get("disciplines") or {}
            group = next((TOPICS[t][0] for t in topics if t in TOPICS), "")
            by_group = {"elevation": ("building sections", "exterior elevations", "wall sections"),
                        "assembly": ("wall sections", "building sections", "details", "general notes", "specifications"),
                        "references": ("general notes", "cover sheet"), "code": ("life safety plan", "cover sheet"),
                        "criteria": ("general notes",), "fire_protection": ("sprinkler plan",)}.get(group, ())
            where = [n for k in by_group for n in pt.get(k, [])]
            disc = {"fire_protection": "fire_protection", "references": "structural", "elevation": "civil"}.get(group)
            if disc:
                where += [x["number"] for x in (discs.get(disc) or {}).get("sheets", [])]
            where = list(dict.fromkeys(w for w in where if w))
            searched = searched + {"elevation": ["level markers on sections and elevations (name over value), LABEL = "
                                                 "value statements, civil spot elevations (FF / FFE), benchmark notes"],
                                   "references": ["every line naming a geotechnical report, survey, testing agency or "
                                                  "special inspections, with the lines that continue it"],
                                   "assembly": ["every line naming the component with a material, thickness, gauge, mil or "
                                                "R-value, on architectural, structural, general and specification sheets"],
                                   }.get(group, ["every criteria / code-analysis / cover / flow-test block, row by row"]
                                         if group in ("code", "criteria", "fire_protection") else [])
        out_extra = {"say": f"{names.capitalize()}: not found in the indexed record. Searched {sheet_count} sheet(s): "
                            + "; ".join(searched) + "."
                            + (f" The sheets that would carry it: {', '.join(where[:8])} (read them before answering)."
                               if where else " No sheet in the set is of the kind that would carry it."),
                     "searched": searched, "do_not_guess": True}
        if where:
            out_extra["sheets_to_read"] = where[:8]
    kinds = sorted({f.get("elevation_kind") for f in hits if f.get("elevation_kind")})
    if kinds:
        from .facts_readers import KIND_MEANING
        out_extra["elevation_kinds"] = {k: KIND_MEANING[k] for k in kinds}
        out_extra["explain"] = ("The set prints elevations in " + (f"{len(kinds)} systems" if len(kinds) > 1 else "one system")
                                + ": " + "; ".join(f"{k} = {KIND_MEANING[k]}" for k in kinds)
                                + (". A civil / survey elevation and the drawings' datum can name the same floor in two systems;"
                                   " every one is listed, none is picked." if len(kinds) > 1 else "."))
    if any(TOPICS.get(t, ("",))[0] == "assembly" for t in topics) and hits:
        out_extra["explain"] = ("Each sheet's naming of the component is listed with its discipline; where disciplines name "
                                "it differently the conflict is listed with both sources, never resolved here.")
    if out_extra_verbatim:
        out_extra["quote_verbatim"] = True       # the hand-off tells the model to quote these texts, never paraphrase
    return {**out_extra, "status": status, "query": topic, "topics": topics, "facts": out_facts, "facts_total": len(hits),
            "conflicts": found_conflicts[:20],
            "coverage": {"sheets_read": cov.get("sheets_read", 0), "sheets_total": sheet_count,
                         "sheets_without_text": cov.get("sheets_without_text") or [],
                         "text_layer_only": cov.get("text_layer_only") or [],
                         "kinds": {t: n for t, n in (cov.get("kinds") or {}).items() if not topics or t in topics} or cov.get("kinds") or {}},
            "meaning": ("Printed statements read from every sheet's visible text and tabulations, each with its sheet "
                        "and quote. not_in_record means no sheet prints it in a form the record reads; a drawing "
                        "drawn as linework (no text layer) is listed under sheets_without_text."),
            "record_state": record.get("state")}
