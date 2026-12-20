"""Schedule kinds by headers AND title, and code families.

The graph's own `kind` judges a title alone in places (Office Building A161A: PORCELAIN TILE AND BASE, PAINT and QUARTZ
SURFACES schedules read as "equipment" although every one is headed FINISH CODE; Set E: ELECTRIC WATER HEATER as
"finish"). The record keeps the graph's kind as `graph_kind` and states its own.
"""
from __future__ import annotations

import re

from .schema import canonical

# kind → does a row key define a code-like entity (code / opening / room / hardware_set / note), and which
DEFINES = {
    "room_finish": "room", "door": "opening", "window": "opening", "hardware": "hardware_set",
    "material": "code", "finish": "code", "lighting_fixture": "code", "electrical_equipment": "code",
    "plumbing_fixture": "code", "mechanical_equipment": "code", "air_distribution": "code", "fire": "code",
    "toilet_accessory": "code", "equipment": "code", "wall_type": "code", "ceiling": "code", "keynotes": "note",
    # every other trade's schedule defines codes too (2026-10-27, B1: "the record must cover every trade")
    "structural": "code", "masonry": "code", "steel": "code", "insulation": "code", "cladding": "code",
    "waterproofing": "code", "roofing": "code", "glazing": "code", "casework": "code", "specialties": "code",
    "signage": "code", "fire_alarm": "code", "fire_sprinkler": "code", "low_voltage": "code", "plumbing_piping": "code",
    "site": "code", "landscape": "code", "demolition": "code",
}
# Schedules whose row keys are never a drawn tag's definition.
NON_DEFINING = {"panel", "revisions", "sheet_index", "title_block", "non_schedule", "conductor", "reference_table",
                "hanger"}

_T = lambda *words: re.compile(r"\b(?:" + "|".join(words) + r")\b", re.I)   # noqa: E731
TITLE_RULES = [
    ("revisions", _T(r"REVISIONS?", r"REV\.? ?HISTORY", r"ISSUE(?:S)? ?LOG")),
    ("sheet_index", _T(r"SHEET INDEX", r"DRAWING INDEX", r"DRAWING LIST", r"SHEET LIST", r"INDEX OF DRAWINGS")),
    ("keynotes", _T(r"KEY ?NOTES?(?: LEGEND)?", r"KEYED NOTES?")),
    ("panel", re.compile(r"^\s*PANEL\b|\bPANEL ?BOARD SCHEDULE|\bPANEL SCHEDULE\b", re.I)),
    ("conductor", _T(r"CONDUCTOR", r"FEEDER SCHEDULE")),
    ("hanger", _T(r"HANGER SCHEDULE")),
    ("room_finish", _T(r"ROOM FINISH(?:ES)?", r"FINISH SCHEDULE - ROOMS?", r"INTERIOR FINISH SCHEDULE")),
    ("hardware", _T(r"HARDWARE SCHEDULE", r"HARDWARE SETS?", r"HDWR? SCHEDULE")),
    ("demolition", _T(r"DEMOLITION", r"DEMO SCHEDULE")),
    ("glazing", _T(r"GLASS(?: TYPES?| SCHEDULE)?", r"GLAZING(?: TYPES?| SCHEDULE)?", r"CURTAIN ?WALL\w*", r"STOREFRONT TYPES?")),
    ("door", re.compile(r"\bDOOR (?:AND FRAME )?SCHEDULE\b|\bDOOR SCHEDULE\b|\bDOORS?\b.*\bSCHEDULE\b", re.I)),
    ("window", _T(r"WINDOW SCHEDULE", r"STOREFRONT SCHEDULE", r"WINDOW TYPES?")),
    ("lighting_fixture", _T(r"LIGHTING FIXTURE", r"LUMINAIRE", r"LIGHT FIXTURE", r"FIXTURE SCHEDULE - LIGHTING")),
    ("site", _T(r"STORM(?: SEWER| DRAIN(?:AGE)?)? STRUCTURES?", r"SANITARY (?:SEWER|STRUCTURES?)", r"MANHOLES?",
                r"CATCH BASINS?", r"(?:DRAINAGE |UTILITY )?STRUCTURE(?: AND PIPE)? SCHEDULE", r"PIPE AND STRUCTURE",
                r"CURB\w*", r"PAVING", r"PAVEMENT", r"STRIPING", r"PARKING", r"HYDRANTS?", r"WATER MAIN", r"SITE UTILIT\w*")),
    ("landscape", _T(r"PLANT(?:ING)? (?:SCHEDULE|LIST|LEGEND)", r"PLANTING", r"LANDSCAP\w*", r"TREES?", r"SHRUBS?",
                     r"IRRIGATION", r"SOD", r"SEEDING")),
    ("plumbing_fixture", _T(r"PLUMBING FIXTURE", r"SHOCK ARREST(?:O|E)R", r"WATER HEATER", r"DRAIN SCHEDULE")),
    ("plumbing_piping", _T(r"PIPE (?:SCHEDULE|MATERIALS?)", r"PIPING(?: SCHEDULE| MATERIALS?)?", r"VALVE SCHEDULE")),
    ("air_distribution", _T(r"AIR DISTRIBUTION", r"AIR DEVICES?", r"DIFFUSER", r"GRILLE", r"REGISTER", r"DUCT\w*")),
    ("mechanical_equipment", _T(r"FAN COIL", r"CONDENSING UNIT", r"HEAT PUMP", r"FAN SCHEDULE", r"AHU", r"RTU",
                                r"ROOFTOP UNIT", r"AIR HANDL\w*", r"PENTHOUSE", r"LOUVER", r"VAV", r"EXHAUST FAN",
                                r"UNIT HEATER", r"BOILER", r"PUMP SCHEDULE", r"MECHANICAL EQUIPMENT")),
    ("fire_alarm", _T(r"FIRE ALARM", r"FA DEVICES?", r"NOTIFICATION APPLIANCES?", r"SMOKE DETECT\w*", r"DETECTION")),
    ("fire_sprinkler", _T(r"SPRINKLER\w*", r"STANDPIPE", r"FIRE PROTECTION")),
    ("specialties", _T(r"TOILET PARTITIONS?", r"TOILET COMPARTMENTS?", r"SPECIALT\w*", r"LOCKERS?", r"CORNER GUARDS?",
                       r"FIRE EXTINGUISHER\w*")),
    ("toilet_accessory", _T(r"TOILET ACCESSOR\w*", r"ACCESSORY SCHEDULE")),
    ("signage", _T(r"SIGNAGE", r"SIGN SCHEDULE", r"SIGN TYPES?")),
    ("low_voltage", _T(r"DATA (?:OUTLETS?|DEVICES?|SCHEDULE)", r"TELECOM\w*", r"COMMUNICATIONS?", r"SECURITY",
                       r"ACCESS CONTROL", r"CCTV", r"CAMERAS?", r"AUDIO ?VISUAL", r"NURSE CALL", r"LOW VOLTAGE",
                       r"INTERCOM", r"PAGING")),
    ("electrical_equipment", _T(r"ELECTRICAL EQUIPMENT", r"DISCONNECT", r"TRANSFORMER", r"MOTOR SCHEDULE")),
    ("wall_type", _T(r"WALL TYPES?", r"PARTITION TYPES?", r"PARTITION SCHEDULE")),
    ("roofing", _T(r"ROOF(?:ING)? (?:SCHEDULE|TYPES?|ASSEMBL\w*)")),
    ("masonry", _T(r"MASONRY", r"CMU", r"BRICK", r"BLOCK SCHEDULE", r"STONE VENEER")),
    ("steel", _T(r"STEEL", r"JOISTS?", r"EMBED\w*", r"LINTELS?", r"MISC\.? METALS?", r"MISCELLANEOUS METALS?",
                 r"BASE PLATES?", r"BRACING", r"DECK(?:ING)? SCHEDULE")),
    ("structural", _T(r"FOOTINGS?", r"PIERS?", r"PILES?", r"CAISSONS?", r"COLUMN SCHEDULE", r"BEAM SCHEDULE",
                      r"GRADE BEAMS?", r"SLAB SCHEDULE", r"REBAR", r"REINFORC\w*", r"CONCRETE (?:SCHEDULE|MIX\w*)",
                      r"SHEAR WALLS?", r"BRACED? WALLS?", r"WOOD STRUCTURAL PANELS?", r"WSP", r"HOLD-?DOWNS?", r"ANCHOR BOLTS?", r"HEADER SCHEDULE", r"FOUNDATION SCHEDULE")),
    ("insulation", _T(r"INSULATION")),
    ("waterproofing", _T(r"WATERPROOF\w*", r"DAMPPROOF\w*", r"AIR BARRIER", r"VAPOR (?:BARRIER|RETARDER)", r"MEMBRANES?",
                         r"SEALANT SCHEDULE", r"FLASHING")),
    ("cladding", _T(r"CLADDING", r"SIDING", r"EXTERIOR (?:WALL )?(?:FINISH(?:ES)?|MATERIALS?)", r"METAL PANELS?", r"ACM",
                    r"EIFS", r"STUCCO")),
    ("casework", _T(r"CASEWORK", r"MILLWORK", r"CABINET\w*", r"COUNTER ?TOPS?")),
    ("ceiling", _T(r"CEILING SCHEDULE", r"CEILING TYPES?")),
    ("material", _T(r"CARPET", r"TILE", r"VINYL", r"LVT", r"VCT", r"RESILIENT", r"RUBBER BASE", r"WALL BASE",
                    r"PAINT", r"COATING", r"LAMINATE", r"QUARTZ", r"SOLID SURFACE", r"WOOD", r"COMPOSITE",
                    r"TERRAZZO", r"STONE", r"MATERIAL", r"FINISH(?:ES)?")),
    ("equipment", _T(r"EQUIPMENT")),
]
# A table whose title says nothing (or only "SCHEDULE") is typed by its header row: (kind, rule, headers needed).
HEADER_RULES = [
    ("landscape", re.compile(r"\bBOTANICAL\b|\bCOMMON NAME\b|\bCALIPER\b|\bROOT ?BALL\b", re.I), 1),
    ("site", re.compile(r"\bINVERT\b|\bRIM(?: ELEV\w*)?\b|^\s*I\.?E\.?\s*$|\bSTRUCTURE (?:NO|ID|TYPE)\b|"
                        r"^\s*(?:SLOPE|DIRECTION|BEARING|NORTHING|EASTING|(?:TOP OF )?GRATE)\b", re.I), 2),
    ("structural", re.compile(r"\bREINF\w*\b|\bBOTTOM BARS?\b|\bTOP BARS?\b|\bFOOTING\b|\bTIES\b|\bVERT\w* BARS\b", re.I), 2),
    ("fire_alarm", re.compile(r"\bCANDELA\b|\bFIRE ALARM\b|\bSTROBE\b|\bHORN\b", re.I), 1),
    ("plumbing_piping", re.compile(r"\bPIPE (?:SIZE|MATERIAL)\b|\bPIPING\b", re.I), 2),
    ("casework", re.compile(r"\bCOUNTERTOP\b|\bCABINET\b|\bCASEWORK\b", re.I), 1),
    ("glazing", re.compile(r"\bGLASS\b|\bGLAZING\b|\bU-?(?:VALUE|FACTOR)\b|\bSHGC\b", re.I), 2),
]
# The graph's schedule_type (the Plan Indexer's, from headers AND title) in the record's kinds.
SCHEDULE_TYPES = {
    "finish-material": "material", "room-finish": "room_finish", "door": "door", "window": "window", "hardware": "hardware",
    "wall-type": "wall_type", "panel": "panel", "feeder": "conductor", "revisions": "revisions", "drawing-index": "sheet_index",
    "keynotes": "keynotes", "lighting-fixture": "lighting_fixture", "plumbing-fixture": "plumbing_fixture",
    "electrical-equipment": "electrical_equipment", "mechanical-equipment": "mechanical_equipment",
    "fixture-equipment": "equipment", "structural": "structural", "masonry": "masonry", "steel": "steel",
    "insulation": "insulation", "cladding": "cladding", "waterproofing": "waterproofing", "roofing": "roofing",
    "glazing": "glazing", "casework": "casework", "specialties": "specialties", "signage": "signage",
    "fire-alarm": "fire_alarm", "fire-sprinkler": "fire_sprinkler", "low-voltage": "low_voltage",
    "air-distribution": "air_distribution", "plumbing-piping": "plumbing_piping", "site": "site", "landscape": "landscape",
    "demolition": "demolition", "room": "room_schedule",
}
# A graph type that is a safety call (rows that can never define a drawn tag) wins over a title word.
_TYPE_WINS = {"revisions", "sheet_index", "panel", "conductor"}
_FINISH_CODE_HEADER = re.compile(r"\bFINISH (?:CODE|TAG|MARK|NO)\b|\bMATERIAL (?:CODE|TAG)\b", re.I)
_ROOM_HEADERS = re.compile(r"^\s*(?:ROOM|RM\.?)\s*(?:NO\.?|NUMBER|#)?\s*$|\bROOM NAME\b", re.I)
_FLOOR_HEADERS = re.compile(r"\bFLOOR\b|\bBASE\b|\bWALLS?\b|\bCEILING\b", re.I)
_DOOR_HEADERS = re.compile(r"\bDOOR\b|\bFRAME\b|\bHARDWARE\b|\bHDW\b", re.I)
_TITLE_BLOCK_WORDS = {"ISSUEDATE", "COMMNO", "DRAWNBY", "CHECKEDBY", "PROJECTNO", "JOBNO", "ISSUED", "DRAWN",
                      "CHECKED", "APPROVED", "DATE", "SCALE", "SHEET", "SHEETNO", "PROJECT", "COMMISSION", "SEAL",
                      "REVISIONS", "REV", "NORTH", "KEYPLAN", "MARK", "DESCRIPTION", "CONSULTANT", "OWNER", "CLIENT"}
_NON_SCHEDULE_HEADER = re.compile(r"\bELEVATION\b|\bSECTION\b|\bDETAIL\b|^\s*\d+/\d+\"? ?= ", re.I)


def title_block_word(text) -> bool:
    return canonical(text) in _TITLE_BLOCK_WORDS


# A door / window schedule's own columns: a mark and the opening's size, frame, hardware or rating. A detail title read
# as a table ("HM DOOR & FRM-WD-HEAD" over "DOOR AS SCHEDULED", "JAMB ANCHOR") or a notes block ("DOOR SCHEDULE
# ABBREVIATIONS AND NOTES") has at most one of them.
_OPENING_COLUMN = re.compile(r"\bMARK\b|\bNO\b\.?|\bNUMBER\b|\bOPENING\b|\bSIZE\b|\bWIDTH\b|\bHEIGHT\b|\bFRAME\b|"
                             r"\bHARDWARE\b|\bHDWE?\b|\bHW\b|\bRATING\b|\bLABEL\b|\bMAT(?:ERIA)?L\b|\bTYPE\b|\bSILL\b|"
                             r"\bHEAD\b|\bOPERATION\b|\bGLAZING\b|\bGLASS\b|^\s*W\s*$|^\s*HT?\s*$", re.I)
_NOT_OPENING_COLUMN = re.compile(r"\bAS SCHEDULED\b|\bSEE\b|\bNOT IN SCOPE\b|\bABBREVIATIONS?\b|\bNOTES?\b", re.I)


def opening_columns(headers) -> int:
    return sum(1 for h in headers or [] if _OPENING_COLUMN.search(str(h or "")) and not _NOT_OPENING_COLUMN.search(str(h or "")))


_OPENING_TITLE = re.compile(r"\b(?:DOOR|WINDOW|STOREFRONT)S?\b.*\bSCHEDULE\b", re.I)


def _opening_schedule(title: str, headers: list[str], schedule_type: str = "") -> bool:
    """A door / window schedule whose own columns name details (DETAIL HEAD / JAMB / SILL / THRESHOLD: the detail each
    opening uses) is no elevation read as a table: the Plan Indexer typed it door or window, or its title says so, and it
    has a schedule's opening columns (stress test 2026-12-15, A-601 "DOOR SCHEDULE" filed as non_schedule)."""
    typed = str(schedule_type or "") in ("door", "window") or bool(_OPENING_TITLE.search(str(title or "")))
    return typed and opening_columns(headers) >= 2


def classify_schedule(title: str, headers: list[str], row_keys: list[str], graph_kind: str = "",
                      other_family: str = "", schedule_type: str = "") -> str:
    """The record's kind (_classify); a door or window kind stands only with two opening columns (opening_columns),
    else the table is a reference table, still linked."""
    kind = _classify(title, headers, row_keys, graph_kind, other_family, schedule_type)
    if kind in ("door", "window") and opening_columns(headers) < 2:
        return "reference_table"
    return kind


def _classify(title: str, headers: list[str], row_keys: list[str], graph_kind: str = "",
              other_family: str = "", schedule_type: str = "") -> str:
    """The record's kind: a specific trade word in the title first, then the graph's schedule_type (the Plan Indexer's,
    headers and title), then the header rules; a revisions / sheet index / panel / feeder type always wins. A table
    nothing types is "reference_table", still linked."""
    title = " ".join(str(title or "").split())
    headers = [str(h or "") for h in headers or []]
    keys = [canonical(k) for k in row_keys or []]
    if keys and sum(k in _TITLE_BLOCK_WORDS or k.startswith(("ISSUEDATE", "COMMNO", "DRAWNBY")) for k in keys) >= 2:
        return "title_block"
    if sum(bool(_NON_SCHEDULE_HEADER.search(h)) for h in headers) >= 2 and not _opening_schedule(title, headers, schedule_type):
        return "non_schedule"      # elevation titles read as headers (Office Building A251A "EQUIPMENT SCHEDULE - AOB")
    typed = SCHEDULE_TYPES.get(str(schedule_type or ""))
    if typed in _TYPE_WINS:
        return typed
    for kind, rule in TITLE_RULES:
        if title and rule.search(title):
            if kind == "equipment" and typed:
                return typed       # "EQUIPMENT SCHEDULE" headed MARK / CFM / MBH: the headers name the trade
            if kind == "door" and not any(_DOOR_HEADERS.search(h) or re.search(r"\bMARK|NO\b", h, re.I) for h in headers):
                continue           # "SCHEDULE DOOR" on a duct sheet (access doors by duct size) is not a door schedule
            if kind == "door" and any(re.search(r"\bDUCT\b", h, re.I) for h in headers):
                return "reference_table"
            if kind == "material" and any(_ROOM_HEADERS.search(h) for h in headers) and \
                    sum(bool(_FLOOR_HEADERS.search(h)) for h in headers) >= 2:
                return "room_finish"
            return kind
    if typed:
        return typed
    if any(_FINISH_CODE_HEADER.search(h) for h in headers):
        return "material"
    for kind, rule, need in HEADER_RULES:
        if sum(bool(rule.search(h)) for h in headers) >= need:
            return kind
    if any(_ROOM_HEADERS.search(h) for h in headers) and sum(bool(_FLOOR_HEADERS.search(h)) for h in headers) >= 2:
        return "room_finish"
    if str(other_family or "").upper() == "DOOR" and not any(re.search(r"\bDUCT\b", h, re.I) for h in headers):
        return "door"
    if any(re.match(r"^\s*CKT\b|^\s*CIRCUIT\b", h, re.I) for h in headers):
        return "panel"
    if graph_kind in ("finish", "room-finish", "room_finish"):
        return "room_finish" if graph_kind != "finish" else "material"
    if graph_kind == "equipment":
        return "equipment"
    return "reference_table"


# Family by the schedule a code is defined in; then by the code's own prefix.
KIND_FAMILY = {"lighting_fixture": "electrical", "electrical_equipment": "electrical", "panel": "electrical",
               "plumbing_fixture": "plumbing", "mechanical_equipment": "mechanical", "air_distribution": "hvac_air",
               "fire": "fire_sprinkler", "toilet_accessory": "specialties", "wall_type": "wall", "ceiling": "ceiling",
               "hardware": "door_hw", "door": "door_hw", "window": "glazing",
               "structural": "structural", "masonry": "masonry", "steel": "steel", "insulation": "insulation",
               "cladding": "cladding", "waterproofing": "waterproofing", "roofing": "roof", "glazing": "glazing",
               "casework": "casework", "specialties": "specialties", "signage": "signage", "fire_alarm": "fire_alarm",
               "fire_sprinkler": "fire_sprinkler", "low_voltage": "low_voltage", "plumbing_piping": "plumbing_piping",
               "site": "site", "landscape": "landscape", "demolition": "demolition"}
# Every family a code can belong to; "other" when nothing says, and the code is still linked.
FAMILIES = ("floor", "base", "wall", "ceiling", "paint", "door_hw", "electrical", "plumbing", "plumbing_piping",
            "mechanical", "hvac_air", "fire_alarm", "fire_sprinkler", "low_voltage", "roof", "site", "landscape",
            "structural", "masonry", "steel", "insulation", "cladding", "waterproofing", "glazing", "casework",
            "specialties", "signage", "demolition", "other")
TITLE_FAMILY = [("base", re.compile(r"\bBASE\b", re.I)), ("paint", re.compile(r"\bPAINT|COATING", re.I)),
                ("ceiling", re.compile(r"\bCEILING|ACOUSTIC", re.I)), ("wall", re.compile(r"\bWALL\b|WALLCOVERING", re.I)),
                ("floor", re.compile(r"CARPET|VINYL|LVT|VCT|RESILIENT|FLOOR|TERRAZZO|TILE|WOOD|STONE", re.I))]
PREFIX_FAMILY = {
    "floor": ("CPT", "CPTT", "CP", "CT", "LVT", "LVP", "VCT", "VT", "RF", "RFT", "RT", "SV", "SVF", "PTF", "PFT", "QT",
              "FT", "EP", "EPX", "RES", "TER", "TZ", "CONC", "SC", "SCF", "WD", "WF", "ST", "STN", "MAT", "WM", "RSF",
              "SDT", "LIN", "F"),
    "base": ("RB", "WB", "PTB", "PBT", "B", "TB", "VB", "CB", "SB", "RBS"),
    "wall": ("PWT", "WT", "WC", "WP", "FRP", "WV", "VWC", "WWT", "ACC", "W"),
    "paint": ("PT", "PTL", "P", "EPT", "PNT"),
    "ceiling": ("ACT", "AC", "GYP", "CLG", "C"),
    "other": ("PL", "QTZ", "SS", "LT", "T", "TA", "MISC"),
}
_PREFIX_INDEX = {p: fam for fam, prefixes in PREFIX_FAMILY.items() for p in prefixes}


def prefix(key: str) -> str:
    m = re.match(r"^([A-Z]+)", canonical(key))
    return m.group(1) if m else ""


def family(key: str = "", schedule_kind: str = "", schedule_title: str = "") -> str:
    if schedule_kind in KIND_FAMILY:
        return KIND_FAMILY[schedule_kind]
    p = prefix(key)
    if schedule_kind in ("material", "finish", "room_finish"):
        if p in _PREFIX_INDEX:
            return _PREFIX_INDEX[p]
        for fam, rule in TITLE_FAMILY:
            if rule.search(schedule_title or ""):
                return fam
        return "other"
    if schedule_kind == "equipment":
        for fam, rule in TITLE_FAMILY:
            if rule.search(schedule_title or ""):
                return fam
        return "mechanical" if re.search(r"\b(?:AHU|RTU|FAN|CU|EF|VAV|FCU)\b", schedule_title or "", re.I) else "other"
    return _PREFIX_INDEX.get(p, "other")


_LEGEND_DISCIPLINE = [("electrical", re.compile(r"\bELECTRICAL\b|\bPOWER\b|\bLIGHTING\b", re.I)),
                      ("plumbing", re.compile(r"\bPLUMBING\b", re.I)),
                      ("mechanical", re.compile(r"\bMECHANICAL\b|\bHVAC\b", re.I))]


def legend_family(legend_title: str, legend_kind: str = "") -> str:
    """The family a legend's codes belong to, from its title ("FIRE ALARM LEGEND" → fire_alarm, "PLANT LEGEND" →
    landscape, "FLOOR FINISH LEGEND" → floor); "" when the title names no trade."""
    title = " ".join(str(legend_title or "").split())
    if legend_kind == "walltype":
        return "wall"
    for kind, rule in TITLE_RULES:
        if title and rule.search(title) and kind not in ("revisions", "sheet_index", "keynotes", "equipment", "panel",
                                                          "conductor", "hanger", "room_finish"):
            if kind in ("material", "finish"):
                return next((fam for fam, r in TITLE_FAMILY if r.search(title)), "")
            return KIND_FAMILY.get(kind, "")
    return next((fam for fam, r in _LEGEND_DISCIPLINE if r.search(title)), "")


FINISH_FAMILIES = {"floor", "base", "wall", "paint", "ceiling"}

# MasterFormat sections that specify a family's codes. A clause of another section that prints the code ("gypsum
# board ... painted PT-1" in 09 29 00) mentions it; it does not specify it.
SPEC_DIVISIONS = {
    "floor": ("03 3", "03 5", "09 0", "09 3", "09 6"), "base": ("09 3", "09 6"), "paint": ("09 9",),
    "wall": ("06 4", "09 2", "09 3", "09 7", "09 8", "09 9", "10 2"), "ceiling": ("09 2", "09 5", "09 8"),
    "door_hw": ("08 1", "08 3", "08 7"), "glazing": ("08 4", "08 5", "08 8"), "electrical": ("26",),
    "plumbing": ("22",), "plumbing_piping": ("22",), "mechanical": ("23",), "hvac_air": ("23",),
    "fire_alarm": ("28",), "fire_sprinkler": ("21",), "low_voltage": ("27", "28"), "roof": ("07 3", "07 4", "07 5", "07 6", "07 7"),
    "specialties": ("10",), "signage": ("10 1",), "casework": ("06 4", "12 3", "12 36"), "landscape": ("32 8", "32 9"),
    "site": ("31", "32", "33"), "structural": ("03", "04", "05"), "masonry": ("04",), "steel": ("05",),
    "insulation": ("07 2",), "waterproofing": ("07 1", "07 2", "07 9"), "cladding": ("07 4", "09 2"),
}


def spec_fits(family: str, section_number: str) -> bool:
    """Whether a section of this number can specify a code of this family; a family the table does not know (other)
    fits every section."""
    prefixes = SPEC_DIVISIONS.get(str(family or ""))
    return not prefixes or str(section_number or "").startswith(prefixes)
_CODE_SHAPE = re.compile(r"^[A-Z]{1,5}-?\d{1,3}[A-Z]?$")
_HYPHEN_CODE = re.compile(r"^[A-Z]{1,5}-\d{1,3}[A-Z]?$")


def code_like(printed_text: str, known_prefixes: set[str]) -> bool:
    """A drawn mark that reads as a code without a definition: a hyphenated letter-number mark (PT-1, PFT-2) or one
    whose prefix a schedule in this set uses or a finish family names (CPT1)."""
    text = re.sub(r"\s+", "", str(printed_text or "").upper())
    if not _CODE_SHAPE.match(text):
        return False
    return bool(_HYPHEN_CODE.match(text)) or prefix(text) in known_prefixes or prefix(text) in _PREFIX_INDEX and len(prefix(text)) >= 2


def row_key_is_code(key: str, schedule_kind: str) -> bool:
    k = re.sub(r"\s+", "", str(key or "").upper())
    if not k or len(k) > 16 or canonical(k) in _TITLE_BLOCK_WORDS:
        return False
    if re.search(r"[\"'″′]", k):
        return False            # sizes ("1/2\"", "8\" TO 12\"") are not marks
    if schedule_kind in ("lighting_fixture", "air_distribution", "plumbing_fixture", "mechanical_equipment", "fire",
                         "equipment", "electrical_equipment", "toilet_accessory", "wall_type", "ceiling",
                         "structural", "masonry", "steel", "insulation", "cladding", "waterproofing", "roofing", "glazing",
                         "casework", "specialties", "signage", "fire_alarm", "fire_sprinkler", "low_voltage",
                         "plumbing_piping", "site", "landscape", "demolition"):
        return (bool(re.match(r"^[A-Z0-9][A-Z0-9./-]{0,9}$", k)) and bool(re.search(r"[A-Z]", k))
                and not re.search(r"[a-zA-Z]\s+[a-zA-Z]", str(key)) and not re.fullmatch(r"[A-Z]{5,}", k))   # not "TOTAL REQUIRED"
    return bool(re.match(r"^[A-Z]{1,6}[-.]?\d{0,4}[A-Z]?(?:[-.]\d{1,3}[A-Z]?)*$", k)) and len(canonical(k)) >= 2
