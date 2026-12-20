"""Sheet meta from the printed sheet number and titles: discipline, sheet type, level(s).

Discipline and sheet type follow the US National CAD Standard / Uniform Drawing System sheet identifier: a discipline
designator (one letter, or a two-letter level-2 designator such as FP or AD), then the sheet-type digit
(0 general, 1 plans, 2 elevations, 3 sections, 4 large-scale views, 5 details, 6 schedules and diagrams, 7-8 user
defined, 9 3D). A building prefix ("607-M-402"), separators (A-101.1) and a suffix (A161A, T001G) are tolerated.
"""
from __future__ import annotations

import re

DISCIPLINES = {
    "G": "general", "H": "hazardous_materials", "V": "survey", "B": "geotechnical", "C": "civil", "L": "landscape",
    "S": "structural", "A": "architectural", "I": "interiors", "Q": "equipment", "F": "fire_protection",
    "P": "plumbing", "D": "process", "M": "mechanical", "E": "electrical", "W": "distributed_energy",
    "T": "telecommunications", "R": "resource", "X": "other", "Z": "contractor", "O": "operations",
}
# Level-2 designators whose first letter alone would mislead (FA is fire alarm, not "fire_protection"+A).
TWO_LETTER = {
    "FP": "fire_protection", "FA": "fire_protection", "FS": "fire_protection",
    "AD": "architectural", "AE": "architectural", "AF": "architectural", "AG": "architectural", "AS": "architectural",
    "AI": "architectural", "AJ": "architectural", "LS": "life_safety", "ID": "interiors", "IN": "interiors",
    "EP": "electrical", "EL": "electrical", "ES": "electrical", "ET": "electrical", "EF": "electrical",
    "ED": "electrical", "EG": "electrical",
    "MH": "mechanical", "MP": "mechanical", "MD": "mechanical", "MI": "mechanical",
    "PL": "plumbing", "PP": "plumbing", "PS": "plumbing", "PD": "plumbing",
    "SD": "structural", "SF": "structural", "SS": "structural", "SB": "structural",
    "CD": "civil", "CG": "civil", "CU": "civil", "CP": "civil",
    "TN": "telecommunications", "TA": "telecommunications", "TY": "telecommunications", "TC": "telecommunications",
    "QH": "equipment", "QF": "equipment",
}
# Three-letter designators read before the two-letter ones: ESC is civil erosion & sediment control, not ES
# (electrical site) + C (e2e round 4: ESC1 was filed under Electrical). EC (erosion control) likewise.
THREE_LETTER = {"ESC": "civil"}
TWO_LETTER["EC"] = "civil"
SHEET_TYPES = {"0": "general", "1": "plans", "2": "elevations", "3": "sections", "4": "large_scale_views",
               "5": "details", "6": "schedules_and_diagrams", "7": "user_defined", "8": "user_defined",
               "9": "3d_representations"}

# California Title 24 energy-compliance sheets (T24-1, T-24.2, T24.1) are energy forms, not telecommunications: the
# "T" there is "Title", and a telecom sheet number never starts "T24"/"T-24" (its second character is the sheet-type
# digit: T-101, T1.01, TN-001).
_TITLE24 = re.compile(r"^\s*(?:\d{1,4}[-. ])?T[-. ]?24(?![0-9])")
_NUMBER = re.compile(r"^\s*(?:\d{1,4}[-. ])?([A-Z]{1,3})[-. ]?(\d)(\d{0,3})(?:[.\-]\d+)*[A-Z]{0,2}\s*$")


def parse_number(sheet_no: str) -> dict:
    """{designator, discipline, sheet_type_digit, sheet_type} from a printed sheet number; {} when it is not one."""
    text = str(sheet_no or "").upper().strip()
    if _TITLE24.match(text):
        return {"designator": "T24", "discipline": "general", "sheet_type_digit": "0", "sheet_type": "general"}
    m = _NUMBER.match(text)
    if not m:
        return {}
    letters, digit = m.group(1), m.group(2)
    if letters[:3] in THREE_LETTER:
        designator, discipline = letters[:3], THREE_LETTER[letters[:3]]
    elif letters[:2] in TWO_LETTER:
        designator, discipline = letters[:2], TWO_LETTER[letters[:2]]
    elif letters[0] in DISCIPLINES:
        designator, discipline = letters[0], DISCIPLINES[letters[0]]
    else:
        return {}
    return {"designator": designator, "discipline": discipline, "sheet_type_digit": digit,
            "sheet_type": SHEET_TYPES.get(digit, "unknown")}


_ORDINALS = {"FIRST": "1", "SECOND": "2", "THIRD": "3", "FOURTH": "4", "FIFTH": "5", "SIXTH": "6", "SEVENTH": "7",
             "EIGHTH": "8", "NINTH": "9", "TENTH": "10", "GROUND": "1"}
_FLOOR = r"(?:FLOOR|FLR\.?|LEVEL|LVL\.?)"
_LEVEL_WORD = re.compile(r"\b(FIRST|SECOND|THIRD|FOURTH|FIFTH|SIXTH|SEVENTH|EIGHTH|NINTH|TENTH|GROUND)\s+" + _FLOOR + r"(?![A-Z])")
_LEVEL_ORD = re.compile(r"\b(\d{1,2})\s*(?:ST|ND|RD|TH)\s+" + _FLOOR + r"(?![A-Z])")
_LEVEL_NUM = re.compile(r"\b" + _FLOOR + r"\s*(?:NO\.?\s*)?(\d{1,2}|B\d?|P\d?|M)\b")
_LEVEL_NAMED = re.compile(r"\b(BASEMENT|CELLAR|MEZZANINE|PENTHOUSE)\b|\bROOF\s+(?:PLAN|LEVEL|FRAMING|DECK)\b|\bLOWER\s+LEVEL\b")


def levels(*titles: str) -> list[str]:
    """Normalized levels a sheet's titles name: "SECOND FLOOR", "LEVEL 2", "LEVEL 02", "2ND FLR" → L2; BASEMENT → B1;
    MEZZANINE → MEZZ; "ROOF PLAN" → ROOF. A sheet with several (an overall plan of two floors) keeps all."""
    out = []
    for title in titles:
        text = " ".join(str(title or "").upper().split())
        for m in _LEVEL_WORD.finditer(text):
            out.append("L" + _ORDINALS[m.group(1)])
        for m in _LEVEL_ORD.finditer(text):
            out.append("L" + str(int(m.group(1))))
        for m in _LEVEL_NUM.finditer(text):
            v = m.group(1)
            out.append("L" + str(int(v)) if v.isdigit() else ("B" + (v[1:] or "1") if v[0] == "B" else
                                                              "MEZZ" if v == "M" else "P" + (v[1:] or "1")))
        for m in _LEVEL_NAMED.finditer(text):
            word = m.group(0)
            out.append("B1" if word in ("BASEMENT", "CELLAR", "LOWER LEVEL") else "MEZZ" if word == "MEZZANINE"
                       else "PH" if word == "PENTHOUSE" else "ROOF")
    return list(dict.fromkeys(v for v in out if v not in ("L0",)))


def view_titles(page: dict | None) -> list[str]:
    """Drawing titles printed on the page (finish_plan.view_titles over the index page's lines)."""
    if not page:
        return []
    from finish_plan import view_titles as read
    try:
        return read(page.get("lines") or [])
    except Exception:   # noqa: BLE001 - a title read is a convenience; the sheet keeps its number
        return []


# Drawing views printed on a sheet decide its type over a number digit that only says "schedules" (live 2026-11-06,
# Coffee Shop: A601 FLOOR FINISH PLAN & SCHEDULE and A610 INTERIOR ELEVATIONS were refused as "a schedules and diagrams sheet,
# not plans"; the title block read only the project name, so the "6" decided). A plan view on a sheet that also carries a
# schedule is a plan; elevation views make it an elevations sheet.
_DIGIT_ONLY = frozenset({"schedules_and_diagrams", "user_defined", "unknown", ""})
_PLAN_VIEW = re.compile(r"\bPLANS?\b|\bRCP\b", re.I)
_NOT_A_VIEW = re.compile(r"\bKEY\s+PLAN\b|\bPLAN\s+(?:NOTES?|LEGEND)\b", re.I)
_ELEVATION = re.compile(r"\bELEVATIONS?\b", re.I)
_ELEVATION_VIEW = re.compile(r"^\s*(?:[A-Z]?\d{1,2}\s+)?(?:(?:INTERIOR|EXTERIOR|BUILDING|ENLARGED|CASEWORK|MILLWORK|"
                             r"TOILET|RESTROOM|KITCHEN|WALL)\s+)*ELEVATIONS?\b(?!.*\b(?:NOTES?|LEGEND|SHALL|ARE|IS)\b)")


def elevation_titles(page: dict | None) -> list[str]:
    """Elevation view titles printed on the page ("INTERIOR ELEVATIONS", "1 INTERIOR ELEVATION @ COFFEE LINE"); notes
    that mention elevations ("REFER TO ELEVATIONS.", "ELEVATION GENERAL NOTES") are not titles."""
    out = []
    for ln in (page or {}).get("lines") or []:
        text = str(ln[0] if isinstance(ln, (list, tuple)) and ln else ln.get("text") if isinstance(ln, dict) else ln or "")
        text = " ".join(text.split()).upper()
        if text and len(text.split()) <= 9 and _ELEVATION_VIEW.match(text) and text not in out:
            out.append(text)
    return out


def sheet_type(number_type: str, *titles: str) -> str:
    """The sheet type: the number's digit type, unless that only says schedules / user defined / nothing and the titles
    (title block, view titles) name a drawing view: a plan view (not a key plan) -> plans, else an elevation ->
    elevations."""
    texts = [t for t in titles if t]
    if number_type == "elevations" and texts:
        # The number's "2" says elevations under the national CAD standard, but many offices number their floor plans
        # A2.xx (live 2026-11-08, Fire Station by Wold: A2.01 MAIN LEVEL FLOOR PLAN and A2.02 FLOOR FINISH PLAN were
        # filed as elevations, the floors procedure took off the cover sheet instead and offered its 3/16" scale). A plan
        # view printed on the sheet, with no elevation view, makes it a plan sheet.
        plan = any(_PLAN_VIEW.search(_NOT_A_VIEW.sub(" ", t)) for t in texts)
        # any title naming elevations too ("PLANS AND ELEVATIONS", an elevation view) keeps the number's answer
        elevation_view = any(_ELEVATION.search(t) for t in texts)
        if plan and not elevation_view:
            return "plans"
    if number_type not in _DIGIT_ONLY:
        return number_type
    if any(_PLAN_VIEW.search(_NOT_A_VIEW.sub(" ", t)) for t in texts):
        return "plans"
    if any(_ELEVATION.search(t) for t in texts):
        return "elevations"
    return number_type


def is_finish_plan(*titles: str) -> bool:
    from finish_plan import is_finish_plan as check
    return any(check(t) for t in titles if t)


# "REFLECTED CEILING" alone or hyphenated too (Michael 2026-12-03: Taunton's A105C file is "...-REFLECTED-CEILING-PLAN-...")
_CEILING_PLAN = re.compile(r"\bREFLECTED[\s_-]+CEILING(?:[\s_-]+PLANS?)?\b|\bRCP\b|\bCEILING[\s_-]+(?:FINISH[\s_-]+)?PLANS?\b", re.I)
_NOT_CEILING_PLAN = re.compile(r"\bDETAILS?\b|\bSECTIONS?\b|\bELEVATIONS?\b|\bLEGEND\b|\bNOTES?\b|\bSCHEDULE\b", re.I)


def is_ceiling_plan(*titles: str) -> bool:
    """A reflected ceiling plan ("FIRST LEVEL REFLECTED CEILING PLAN", "RCP - LEVEL 2"): the plan whose finish tags
    name each room's ceiling. Not a floor finish plan (finish_plan.is_finish_plan keeps it out of floor work)."""
    return any(_CEILING_PLAN.search(t) and not _NOT_CEILING_PLAN.search(t) for t in titles if t)


# Families a schedule's codes belong to, by the discipline that draws them.
FAMILY_DISCIPLINES = {
    "floor": {"architectural", "interiors"}, "base": {"architectural", "interiors"},
    "wall": {"architectural", "interiors"}, "ceiling": {"architectural", "interiors"},
    "paint": {"architectural", "interiors"}, "door_hw": {"architectural", "interiors"},
    "electrical": {"electrical", "telecommunications"}, "plumbing": {"plumbing"}, "mechanical": {"mechanical"},
    "fire": {"fire_protection"}, "roof": {"architectural"}, "site": {"civil", "landscape"},
    "plumbing_piping": {"plumbing"}, "hvac_air": {"mechanical"}, "fire_alarm": {"fire_protection", "electrical"},
    "fire_sprinkler": {"fire_protection"}, "low_voltage": {"telecommunications", "electrical"},
    "landscape": {"landscape", "civil"}, "structural": {"structural"}, "masonry": {"architectural", "structural"},
    "steel": {"structural", "architectural"}, "insulation": {"architectural"}, "cladding": {"architectural"},
    "waterproofing": {"architectural"}, "glazing": {"architectural"}, "casework": {"architectural", "interiors"},
    "specialties": {"architectural", "interiors"}, "signage": {"architectural", "interiors"},
    "demolition": {"architectural", "interiors", "structural", "mechanical", "electrical", "plumbing", "civil"},
}
