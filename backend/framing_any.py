"""Framing on any vector plan: walls from the sheet's own linework, typed by the set's wall tags, never an empty answer.

Live 2026-10-19 (owner: "we need to get this stuff working and make sure were not refusing to do takeoffs on this stuff
across unseen projects"): framing_takeoff read only a WALL TYPES legend drawn as hatch swatches on the picked sheet
(wall_types.py, Multi-Trade A1.0) and came back with nothing on three new sets: Bank types its walls with
tags (SS-358, SS-6-BR ...) and a WALL LEGEND of section details on A-1.1, in outlined lettering only the plan index's
OCR reads; Restaurant tags A1 / B1 and keeps its types on A001; USDA Mt Sterling has no legend at all.

1. LEGEND, anywhere in the set. A title (WALL TYPES, PARTITION TYPES, WALL LEGEND, WALL & PARTITION TYPES, EXTERIOR /
   INTERIOR WALL TYPES) on any sheet, from the page's text layer and the index's lines. Its type labels are the short
   codes near the title that the plan also prints as tags; each label's description is the wall-ish text under it in its
   column, read with wall_types.describe (stud size, gauge, spacing, board sides).
2. WALLS. wall_boxes.wall_lines gives the sheet's wall lines (heavy strokes, paired thin envelope lines, light partitions
   the wall network vouches for). A merged line whose own faces lie SPREAD_FT apart is a wall (a partition's two faces
   merge into one line); two single-face lines PAIR_FT apart that overlap along their length are one wall too. Every
   candidate is then held to its TWO FACES (two_faced): it stands only where two strokes a wall thickness apart
   (WALL_FACES_FT) are both drawn along it, so a lone grid, section, dimension or leader line is never framed; a
   dimension's extension lines (a tick at their end) are never faces, and a double line running straight through walls
   out to nothing is a grid line (drop_crossing_lines). Only the plan drawings count: wall pieces are grouped by touch,
   and groups much smaller than the largest (a legend's section details, a key plan) are left out.
3. TYPE. Each tag on the plan types the wall it sits on (nearest centreline within TAG_REACH_FT), and the type runs on
   along that wall line across door gaps. A wall no tag reaches is carried as option A: the type most tagged on that
   side of the building (exterior: a wall on the drawing's outer footprint; interior otherwise), else a stated default, each
   with a Decision naming the LF carried.
4. HEIGHT. The set's own TOP OF STUD / PLATE / WALL / FRAMING or ceiling heights when printed, else DEFAULT_HEIGHT_FT
   carried as a Decision. Never a question, never a stop.

Deterministic, no model call. Feet on the sheet; *_norm are page fractions in the visual frame.
"""
from __future__ import annotations

import collections
from pathlib import Path
import math
import re

PAIR_FT = (0.25, 1.4)          # two faces this far apart are one wall (2x4 + board 0.38 ft ... 8" CMU + veneer 1.3 ft)
OVERLAP_MIN_FT = 1.0           # ...along at least this much of their length
MIN_RUN_FT = 1.5               # a wall piece shorter than this is a jamb, a tag box or a scrap
TOUCH_FT = 1.2                 # wall pieces this close belong to one drawing
GROUP_KEEP = 0.2               # a drawing with under this share of the largest drawing's LF is a detail or a key plan
GROUP_MIN_LF = 40.0
NEAR_PLAN_FT = 12.0            # a smaller group of walls inside a kept drawing's footprint (grown this much) is part of it
TAG_REACH_FT = 3.0             # a wall tag types the wall whose centreline is this close
EXTERIOR_TAG_REACH_FT = 6.0    # ...an outside wall's tag sits out past it, among the dimension strings
CARRY_GAP_FT = 4.5             # a type runs on along its wall line across a gap this wide (a door)
EXTERIOR_CARRY_GAP_FT = 12.0   # ...and along an outside wall across a storefront or window bay
ABOVE_COL = 0.15               # a legend label's column, to its right (page fractions)
ABOVE_REACH = 0.25             # how far above its label a legend may draw a type's build-up
PROBE_FT = 120.0               # a probe square to a wall that meets no wall of its drawing this far out has left the building
SAMPLES = 7
ESCAPE_SHARE = 0.6             # most probes on one side escaping (one gap, one open lobby is not enough) = an outside wall
DEFAULT_HEIGHT_FT = 10.0
DEFAULT_INTERIOR = {"label": "INTERIOR WALL (type not shown)", "stud_in": 3.625, "spacing_in": 16.0, "board_sides": 2,
                    "text": "carried: 3-5/8\" metal studs @ 16\" o.c., gypsum board both sides"}
DEFAULT_EXTERIOR = {"label": "EXTERIOR WALL (type not shown)", "stud_in": 6.0, "spacing_in": 16.0, "board_sides": 1,
                    "text": "carried: 6\" studs @ 16\" o.c., gypsum board inside face"}

# a legend's title is the whole line: "WALL TYPES", "EXTERIOR WALL TYPES", "WALL LEGEND", "WALL & PARTITION TYPES", "WALL
# TYPES-" (Buncombe A1.1). A note that mentions one ("WALL TYPE TAG. REFER TO WALL TYPE SHEET A001", Restaurant A110) or a
# structural schedule is no legend. "INTERIOR WALL ASSEMBLIES" titles one too (Challis A01/A101); "WALL ASSEMBLY NOTES:"
# does not.
LEGEND_TITLE = re.compile(r"^\s*(?:(?:(?:EXTERIOR|INTERIOR|NEW|TYPICAL)\s+)?(?:WALL|PARTITION)S?(?:\s*(?:&|AND)\s*PARTITIONS?)?"
                          r"\s+(?:TYPES?|LEGEND|ASSEMBLIES)(?:\s+LEGEND)?|WALLS?\s*/\s*PARTITIONS?)\s*[:#-]?\s*$", re.I)
# "WALLS / PARTITIONS" heads Publix A2.1's hexagon legend. A singular "PARTITION ASSEMBLY" / "WALL ASSEMBLY" is a leader
# note in a detail (Publix A9.1: it made the sheet's 31 detail bubbles the legend) or a view title (Penske A1.1 "EXT.
# INSULATION WALL ASSEMBLY"), never the legend's heading
# ...and so is a schedule's column head over the type marks ("WALL TYPE #", Milwaukee G001). A title that ends a
# sentence ("SEE FLOOR PLAN FOR" / "PARTITION TYPE" in a detail, the line above ending on such a word) is a note: a sheet
# titled only so yields to any sheet with a real title (Milwaukee A102: its detail note outranked G001, and the plan's
# detail bubbles and finish tags - D3, A5, POR-1 - became 13 wall types; Joplin, whose G-111 has no title the reader
# knows, still reads its bubble legend round such a note)
RUN_ON = re.compile(r"\w\s+(?:FOR|OF|TO|AT|ON|IN|WITH|BY|SEE|AND|OR|THE|AN|A|PER)\s*$", re.I)
EXTERIOR_TEXT = re.compile(r"\b(EXTERIOR|OUTSIDE|BRICK|VENEER|STONE|LIMESTONE|ACM|SHEATHING|AIR\s+BARRIER|EIFS|SIDING|"
                           r"RIGID\s+INSUL\w*)\b", re.I)
# a wall type label: letters and digits ("A1", "2E", "SS-358"), a hyphenated code ("SS-CMU-6-ACM"), or "TYPE X" ("WALL
# TYPE- TYP. 1", Buncombe A1.1). A bare number or word is a grid bubble, a room or a note ("4", "OPEN", "DN"), never a
# type, unless the legend names it so ("TYPE 1"). Up to five characters unhyphenated (Challis A101: "EW6BB", existing
# 2x6 + new 2x6 + 2 layers of board each side).
TYPE_LABEL = re.compile(r"^(?:(?:WALL\s+)?TYPE\b\s*[-:.]?\s*(?:TYP\.?\s*)?[\"']?([A-Z0-9]{1,4})[\"']?|((?=[A-Z0-9-]*[A-Z])(?=[A-Z0-9-]*\d)[A-Z0-9]{1,5}(?:-[A-Z0-9]{1,5}){0,4})|"
                        r"([A-Z]{1,4}(?:-[A-Z0-9]{1,5}){1,4}))$")
# a legend that numbers its types (Burlington Hamilton A1.1: a boxed 1..7 heading each FRAMING / HEIGHT / ASSEMBLY /
# INSULATION table, "WALL TYPE" set beside the box; New Vista A-101: boxed 1 and 2 under plan sections whose build-up is
# keynote codes). A bare number is a type only in one of those two settings: elsewhere it is a dimension, a note or a grid.
DIGIT_LABEL = re.compile(r"^\d{1,2}$")
KEYNOTE_CODE = re.compile(r"^\d{6}\.[A-Z]\d{2}$")      # a spec-section keynote (092216.B04 = 3 5/8" METAL STUDS AT 1'-4" O.C.)
# the names a GRAPHIC SYMBOLS key sets beside its symbols; a "PARTITION TYPE" among them names the hexagon, not a legend
SYMBOL_KEY = re.compile(r"\b(DOOR\s+(?:MARK|TAG|NUMBER)|WINDOW\s+(?:MARK|TAG|TYPE)|ROOM\s+(?:NAME|NUMBER|TAG)|SHEET\s+(?:NUMBER|NO)|"
                        r"DETAIL\s+(?:NUMBER|NO|MARK)|ELEV(?:ATION)?\.?\s+(?:INDICATOR|NUMBER|MARK)|SECTION\s+(?:CUT|MARK|NUMBER|INDICATOR)|"
                        r"REVISION|KEYNOTE|GRID\s+LINE|NORTH\s+ARROW|MATCH\s*LINE)\b", re.I)
GLYPH_H = 0.03                 # a "text" line taller than this is a drawn shape the reader took for a letter (a restaurant plan (A9.0): hatch strokes as "I")
# a legend that draws each type as a detail title (Joplin G-111: a circled "A" with "GYPSUM BOARD BOTH SIDES" set beside it)
# names its types by a bare letter; a bare letter is a grid bubble unless a wall title sits right beside it on its row
BUBBLE_LABEL = re.compile(r"^[A-Z]{1,2}$")
# a two-letter bubble (Publix A2.1: CP COOLER PANEL, FP FREEZER PANEL) is never a word of a caption broken into lines
BUBBLE_STOP = {"OF", "IS", "AS", "TO", "IN", "ON", "OR", "AT", "BY", "EX", "NO", "DN", "UP", "CL", "EQ", "GA", "RE", "WD", "MT", "ST", "EA", "ID", "OD", "AN", "BE", "DO", "GO", "IF", "IT", "MY", "SO", "US", "WE", "AM", "PM", "LB", "SF", "SY", "LF"}
# a label shaped like a door / window / section / detail mark: one or two letters and a number ("D19", "W3", "C-1", "A2.1")
MARK_LIKE = re.compile(r"^[A-Z]{1,2}-?\d{1,3}(?:\.\d)?$")


def _prefix(label: str) -> str:
    return re.match(r"[A-Z]*", str(label or "").upper()).group(0)


WALL_WORD = re.compile(r"\b(PARTITIONS?|WALLS?|STUDS?|GYP\w*|GWB|CMU|FURRING|ASSEMBL\w*|RATED)\b", re.I)


def _wall_word_near(label: str, lines: list) -> bool:
    """A line of the sheet that prints the label as a word beside a wall word ("R1 1 Hour Rated Fire Partition")."""
    return any(label in _tokens(ln.get("text")) and WALL_WORD.search(str(ln.get("text") or "")) for ln in lines)
WALL_TITLE = re.compile(r"\b(WALLS?|PARTITIONS?|FURR\w*|STUDS?|GYP\w*|GWB|CMU|MASONRY|RATED|PANEL|HAT\s+CHANNEL)\b", re.I)
FRACTION_START = re.compile(r"^\d{1,2}/\d{1,2}\b")    # "5/8 MTL. STUDS" right of a lone "3": the dimension "3 5/8" broken in two
UNIT_START = re.compile(r"^(?:GA\.?\b|GAUGE|INCH|MILS?\b|O\.?\s*C\b|\"|''|”|LBS?\b|PSF\b|PCF\b|#)", re.I)   # ...or a gauge, inch mark or unit
UL_DESIGN = re.compile(r"^[A-Z]\d{3,4}$")             # "U356", "L514": a UL design number, named beside its rating or its description
RATING_WORD = re.compile(r"\d\s*-?\s*(?:HR|HOUR)", re.I)
EXAMPLES_HEAD = re.compile(r"^\s*EXAMPLES?\s*:?\s*$", re.I)
NOTES_HEAD = re.compile(r"\bNOTES\s*:?\s*$", re.I)
BESIDE_GAP = 0.02              # the title starts this close past the bubble (page fraction)
BESIDE_ROWS = 1.5              # ...its middle within this many bubble heights of the bubble's middle
ROOM_OR_DOOR_NO = re.compile(r"^\d{3,4}[A-Z]?$")   # "100A", "1203": door and room numbers; wall types are short ("2E")
RATING_LIKE = re.compile(r"^\d-?HRS?$|^\d\s*HOUR$")  # "1HR", "2-HR": a fire rating in a tag key, not a type
R_VALUE = re.compile(r"^R-\d{1,2}$|^R\d{2}$")          # "R-13": insulation, not a type (Highline's "R1" rated partition stays)


def _never_type(k: str) -> bool:
    """A token no legend uses as a wall type: a door / room number, a fire rating, an R-value, a code with a leading
    zero ("00" / "07" / "0J": a tag symbol's placeholder or a note number, Everett Station A-501, Penske A-101)."""
    return bool(ROOM_OR_DOOR_NO.match(k) or RATING_LIKE.match(k) or R_VALUE.match(k) or (len(k) > 1 and k[0] == "0")
                or re.match(r"^[A-Z]{1,2}0\d$", k))     # "C01" / "C03": a zero-padded assembly or detail number (Everett A-0.0's ceiling tags)
DOORISH = re.compile(r"\b(DOORS?|FROSTED|GLASS|GLAZ\w*|HOLLOW\s+METAL|FRAME|LEAF|HARDWARE|BARN|SLIDING|WOOD)\b", re.I)
WALL_BUILD = re.compile(r"\b(STUDS?|GYP\w*|GWB|BOARD|CMU|MASONRY|SHEATHING|FURR\w*|INSUL\w*)\b", re.I)
# a legend that names its types in the caption under each section, the label leading the line (Highline A7.01:
# "R1 1 Hour Rated Fire Partition", "A1, A2 Sound Retardant Partition", "A1 = 3 5/8\" MTL STUDS @ 16\" OC"): the
# leading labels, then "=" and a build-up or a name that says wall or partition
CAPTION_LABELS = re.compile(r"^([A-Z]{1,3}\d{1,3}[A-Z]?(?:\s*(?:,|&|AND)\s*[A-Z]{1,3}\d{1,3}[A-Z]?)*)\s*(=\s*|\s+)(.+)$")
CAPTION_NAME = re.compile(r"\b(WALLS?|PARTITIONS?|FURR\w*)\b", re.I)
SHEET_REF = re.compile(r"^(?:A|AE|AD|AS|AF|AI|M|MH|MP|ME|E|EP|EL|P|PL|S|C|G|L|T|FP|FA|ID|I|H|D|Q|V)-?\d{3}(?:\.\d+)?$")


def _not_door_marks(types: list[dict]) -> list[dict]:
    """A door schedule printed beside the wall legend reads as more 'types' (Office AE-100: D02..D18, 'WOOD / FROSTED
    GLASS'): a letter group whose entries mostly describe doors and frames, not studs and board, is the door schedule's
    marks; a sheet reference ('AE-301') is never a type."""
    groups = collections.defaultdict(list)
    for t in types:
        groups[re.match(r"[A-Z]*", t["label"]).group(0)].append(t)
    out = []
    for pre, ts in groups.items():
        described = [t for t in ts if t.get("text")]
        doorish = [t for t in described if DOORISH.search(t["text"]) and
                   len(WALL_BUILD.findall(t["text"])) <= len(DOORISH.findall(t["text"])) // 2]
        if described and len(doorish) >= 0.6 * len(described) and len(described) >= 3:
            continue
        out.extend(t for t in ts if not SHEET_REF.match(t["label"]))
    return out


WALLISH = re.compile(r"\b(STUDS?|GA\b|GAUGE|O\.?C\.?|GYP\w*|GWB|BOARD|CMU|MASONRY|BRICK|VENEER|SHEATHING|FURR\w*|"
                     r"INSUL\w*|PLYWOOD|WOOD|METAL|ACM|STONE|LIMESTONE)\b", re.I)
HEIGHT_TEXT = re.compile(r"(?:(TOP\s+OF\s+(?:STUDS?|PLATES?|WALLS?|FRAMING|PARTITIONS?))|(CLG\.?|CEILING)\s*(?:HT\.?|HEIGHT|HGT\.?)?)"
                         r"\s*(?:EL\.?|ELEV\.?|=|:|@|AT)?\s*\+?\s*(\d{1,2})\s*'\s*-?\s*(\d{1,2}(?:\s+\d/\d)?)?\s*\"?", re.I)
CODE_TOKEN = re.compile(r"[A-Z0-9][A-Z0-9-]{0,24}")


# ── 1. legend ────────────────────────────────────────────────────────────────────────────────────────────────────────
def _center(b):
    return ((b[0] + b[2]) / 2, (b[1] + b[3]) / 2)


def _tokens(text: str) -> list[str]:
    return CODE_TOKEN.findall(str(text or "").upper())


NOTE_LINE = re.compile(r"^\s*(\d{1,2}[.)]|[A-Z][.)])\s")


def _buildup_line(text: str) -> bool:
    """A line of a wall type's build-up ("6\" 20 GA METAL STUDS AT 16\" O.C.", "FACE BRICK"), not a numbered general note or a
    paragraph (Restaurant A001: "5. REFER TO A110 AND A120 FOR LOCATIONS OF PLYWOOD BLOCKING ...")."""
    t = str(text or "").strip()
    hits = len(WALLISH.findall(t))
    # a tabular legend writes a whole build-up on one line (Penske A1.1: "3 5/8\" METAL STUDS 16\" O.C. WITH 5/8\" GYPSUM
    # BOARD (ONE SIDE) EXTENDING A", 85 characters): longer than a note's line, but dense with wall words and no note's verb
    sized = bool(re.match(r"^\d{1,2}(?:[ -]\d/\d{1,2})?\s*\"", t))    # "8\" CMU WALL, REFER TO STRUCTURAL PLANS FOR HEIGHT..."
    return (((hits >= 1 and len(t) <= 70) or (hits >= 3 and len(t) <= 120 and not NOTE_SENTENCE.search(t)) or (sized and hits >= 1 and len(t) <= 120))
            and not NOTE_LINE.match(t) and not TYPE_LABEL.match(t.upper()) and not GROUP_HEAD.match(t) and not LEGEND_TITLE.match(t))


def _titled_bubble(ln: dict, lines: list) -> list:
    """The wall title lines set just right of a bare-letter bubble on its row ("GYPSUM BOARD BOTH SIDES" / "NON-RATED -
    TYPICAL" beside a circled A), [] when none: a grid bubble or a door mark has no wall title beside it."""
    x0, y0, x1, y1 = ln["bbox"]
    h, cy = max(y1 - y0, 1e-4), (y0 + y1) / 2
    near = [o for o in lines if o is not ln and x1 <= o["bbox"][0] <= x1 + BESIDE_GAP
            and abs(_center(o["bbox"])[1] - cy) <= BESIDE_ROWS * h]
    if not near:
        return []
    nearest = min(near, key=lambda o: o["bbox"][0])
    if FRACTION_START.match(nearest["text"].strip()) or UNIT_START.match(nearest["text"].strip()):
        return []           # "3" then "5/8 MTL. STUDS", "18" then "GA. METAL STUDS", "10" then "\" METAL STUD FRAMING": a
                            # dimension or gauge the reader broke in two (Little Caesars G-101, Burlington A1.1)
    if nearest["bbox"][0] - x1 < 0.002 and re.match(r"^[A-Z]", nearest["text"].strip()) and len(ln["text"].strip()) == 1:
        return []           # "F" then "IRE-RATED WALL" with no gap: one word the reader broke after its first letter (Publix A2.1)
    if any(WALL_TITLE.search(o["text"]) and _view_title(o, lines) for o in near):
        return []           # a detail's number beside its view title ("8 QUARRY TILE TO STUD WALL / SCALE: 3\" = 1'-0\"",
                            # Publix A9.1: six floor details read as wall types)
    return near if any(WALL_TITLE.search(o["text"]) for o in near) else []


BLOCK_HEAD = re.compile(r"\b(LEGEND|SCHEDULE|KEY|NOTES?|SYMBOLS?|ABBREVIATIONS?)\s*:?\s*$", re.I)


def _other_block(ln: dict, h, lines: list) -> bool:
    """The line stands under another block's heading (a LEGEND / SCHEDULE / KEY / NOTES line in its column, within a few
    rows above it) that starts right of the label's column: that block's line, not the label's build-up."""
    cx, cy = _center(ln["bbox"])
    return any(o is not ln and BLOCK_HEAD.search(o["text"].strip()) and o["bbox"][0] > h[0] + 0.05
               and abs(o["bbox"][0] - ln["bbox"][0]) < 0.03 and 0 < cy - _center(o["bbox"])[1] < 0.12 for o in lines)


SCHEDULE_HEAD = re.compile(r"\b(SCHEDULE|ABBREVIATIONS?)\s*:?\s*$", re.I)


def _in_schedule(ln: dict, lines: list) -> bool:
    """The label is a row of a schedule that is not about walls (Publix A2.1: MEN-1 / WOMEN-1 in the DOOR SCHEDULE's room
    column; Horizon A100: FEC-1 / FEC-2 under FIRE EXTINGUISHER & CABINET SCHEDULE): a SCHEDULE heading over it, within
    half a page, spanning its column, that names no wall."""
    cx, cy = _center(ln["bbox"])
    x0, y0, x1, y1 = ln["bbox"]
    stacked = any(o is not ln and abs(o["bbox"][0] - x0) < 0.01 and 0 < abs(o["bbox"][1] - y0) < 0.05
                  and TYPE_LABEL.match(_norm(o["text"])) for o in lines)       # rows of marks stack in the column
    if not stacked:
        return False
    for o in lines:
        if o is ln or not SCHEDULE_HEAD.search(o["text"].strip()) or WALL_TITLE.search(o["text"]):
            continue
        oy = _center(o["bbox"])[1]
        if 0 < cy - oy < 0.45 and o["bbox"][0] - 0.1 <= cx <= o["bbox"][2] + 0.1:
            return True
    return False


def _legend_height(labels: list, lines: list, beside: dict, exempt: set) -> float:
    """The lettering height of the legend's own labels: among the label heights, clustered within a third, the cluster
    whose members most often stand in a row or column of three or more and carry a title or caption beside them."""
    items = [(k, ln, ln["bbox"][3] - ln["bbox"][1]) for k, ln in labels if id(ln) not in exempt]
    if not items:
        return 0.0
    clusters: list[dict] = []
    for h in sorted(h for _, _, h in items):
        for c in clusters:
            if 0.75 * c["med"] <= h <= 1.33 * c["med"]:
                c["hs"].append(h)
                c["med"] = sorted(c["hs"])[len(c["hs"]) // 2]
                break
        else:
            clusters.append({"hs": [h], "med": h})

    def caption(ln):
        cy = _center(ln["bbox"])[1]
        return id(ln) in beside or any((_buildup_line(o["text"]) or CAPTION_NAME.search(o["text"]))
                                       and 0 <= o["bbox"][0] - ln["bbox"][2] < 0.03 and -0.004 < _center(o["bbox"])[1] - cy < 0.014 for o in lines)

    def score(c):
        mem = [ln for _, ln, h in items if 0.75 * c["med"] <= h <= 1.33 * c["med"]]     # the cluster's own members
        aligned = 0
        for ln in mem:
            cx, cy = _center(ln["bbox"])
            row = sum(1 for o in mem if o is not ln and abs(_center(o["bbox"])[1] - cy) < 0.004)
            col = sum(1 for o in mem if o is not ln and abs(o["bbox"][0] - ln["bbox"][0]) < 0.004)
            aligned += 1 if (row >= 2 or col >= 2) else 0
        return (aligned + 0.5 * sum(1 for ln in mem if caption(ln)), c["med"])

    return max(clusters, key=score)["med"]


def _suffix_headed(k: str, ln: dict, lines: list) -> bool:
    """The label's letters stand alone as a column head over it (within a few rows, in its column)."""
    m = re.match(r"^\d{1,2}([A-Z]{1,2})$", k)
    if not m:
        return False
    cx, cy = _center(ln["bbox"])
    return any(o is not ln and o["text"].strip().upper() == m.group(1) and abs(_center(o["bbox"])[0] - cx) < 0.02
               and 0 < cy - _center(o["bbox"])[1] < 0.08 for o in lines)


def _lone(ln: dict, lines: list) -> bool:
    """Nothing printed right before it on its row: a bubble's letters, not a word of a caption broken into lines."""
    x0, y0, x1, y1 = ln["bbox"]
    cy, h = (y0 + y1) / 2, max(y1 - y0, 1e-4)
    return not any(o is not ln and 0 <= x0 - o["bbox"][2] < 0.015 and abs(_center(o["bbox"])[1] - cy) < 0.8 * h for o in lines)


def _ul_design(ln: dict, lines: list) -> bool:
    """A UL design number (Town View G004: "1 Hr.  U356  5/8 in. (15.9 mm) Fire-Shield Gypsum Board applied ..."): a
    letter and three or four digits, with a rating just left of it on its row or its description running right of it."""
    if not UL_DESIGN.match(ln["text"].strip().upper()):
        return False
    x0, y0, x1, y1 = ln["bbox"]
    cy, h = (y0 + y1) / 2, max(y1 - y0, 1e-4)
    for o in lines:
        if o is ln:
            continue
        ocy = _center(o["bbox"])[1]
        if abs(ocy - cy) <= 0.006:
            if 0 <= x0 - o["bbox"][2] < 0.04 and RATING_WORD.search(o["text"]):
                return True
            if 0 <= o["bbox"][0] - x1 < 0.03 and len(o["text"].strip()) >= 40:
                return True
            if -0.002 <= x0 - o["bbox"][2] < 0.01 and re.search(r"\bUL\b\s*$", o["text"].strip(), re.I):
                return True     # "(PER UL U356 - REFER TO UL LISTING)" on one row
        elif abs(o["bbox"][0] - x0) < 0.012 and 0 < y0 - o["bbox"][1] < 2.2 * h and re.search(r"\bUL\b\s*$", o["text"].strip(), re.I):
            return True         # ...or wrapped: "SHEATHING (PER UL" over "U356 - REFER TO UL" (Town View G004)
    return False


def _code_table(ln: dict, lines: list) -> bool:
    """One row of a key or abbreviation table (Everett Station A-0.0: ASSEMBLY TYPE PREFIXES, M / C / PC / SF / SP ... each
    with its meaning beside it; an ARCHITECTURAL ABBREVIATIONS column): three or more short letter codes stacked in its
    column within a few rows."""
    x0, y0, x1, y1 = ln["bbox"]
    return sum(1 for o in lines if o is not ln and abs(o["bbox"][0] - x0) < 0.008 and abs(o["bbox"][1] - y0) < 0.06
               and re.match(r"^[A-Z]{1,3}$", o["text"].strip().upper())) >= 3


def _abbreviation_row(ln: dict, lines: list) -> bool:
    """One row of an abbreviations list (Everett Station A-0.0: AB ANCHOR BOLT / ABV ABOVE / ... / P-LAM PLASTIC LAMINATE,
    columns of forty): four or more short codes stacked in its column within a few rows, and fewer than a third of them
    with a wall word beside them (a legend's stacked boxed letters, Krieg DeVault A001, each name a wall)."""
    x0, y0, x1, y1 = ln["bbox"]
    if not re.match(r"^[A-Z][A-Z0-9.-]{1,5}$", ln["text"].strip().upper()):
        return False        # an abbreviation is two or more characters led by a letter; a boxed number never is
    stack = [o for o in lines if abs(o["bbox"][0] - x0) < 0.006 and abs(o["bbox"][1] - y0) < 0.1
             and re.match(r"^[A-Z][A-Z0-9.-]{1,5}$", o["text"].strip().upper())]    # single letters: letter-spaced text, not codes
    if len(stack) < 5:
        return False
    def walled(o):
        oy = _center(o["bbox"])[1]
        return any(p is not o and 0 <= p["bbox"][0] - o["bbox"][2] < 0.03 and abs(_center(p["bbox"])[1] - oy) < 0.004
                   and WALL_TITLE.search(p["text"]) for p in lines)
    return sum(1 for o in stack if walled(o)) < len(stack) / 3


def _example_entry(ln: dict, lines: list) -> bool:
    """A worked example of a tag key ("EXAMPLES: / SF1 = METAL STUD FULL-HEIGHT INTERIOR WALL ASSEMBLY, TYPE #1", Harlan
    Hotel A-0.0): an "=" right of the label on its row, under an EXAMPLES heading in its column."""
    x0, y0, x1, y1 = ln["bbox"]
    cy = (y0 + y1) / 2
    eq = any(o is not ln and o["text"].strip() in ("=", ":") and 0 <= o["bbox"][0] - x1 < 0.015
             and abs(_center(o["bbox"])[1] - cy) < 0.005 for o in lines)
    return eq and any(EXAMPLES_HEAD.match(o["text"]) and abs(o["bbox"][0] - x0) < 0.03 and 0 < y0 - o["bbox"][1] < 0.05 for o in lines)


def _note_block_lines(lines: list) -> set:
    """ids of the lines of a NOTES block (a heading ending in NOTES, the numbered or prose lines under it in its column,
    Horizon A100 "WALL LEGEND NOTES:"): a note about the walls, never a type's build-up."""
    out = set()
    for hd in lines:
        if not NOTES_HEAD.search(hd["text"].strip()):
            continue
        hx, hy = hd["bbox"][0], hd["bbox"][3]
        hcy = _center(hd["bbox"])[1]
        # the block runs right to the next heading on the heading's row (Penske A1.1: GENERAL NOTES, then WALL TYPES, then
        # KEYED NOTES across the top; the wall types are not the general notes' block)
        right = min([o["bbox"][0] - 0.01 for o in lines if o is not hd and o["bbox"][0] > hd["bbox"][2]
                     and abs(_center(o["bbox"])[1] - hcy) < 0.008 and (o["bbox"][3] - o["bbox"][1]) >= 0.8 * (hd["bbox"][3] - hd["bbox"][1])
                     and len(o["text"].strip()) >= 4] + [hx + 0.35])
        # ...and only as wide as its own numbered lines reach (Everett Station A-0.0: WALL NOTES beside the WF3c section;
        # the section's "INSULATION (FULL STUD DEPTH)" is not a note)
        numbered = [o for o in lines if o is not hd and hy - 0.002 <= o["bbox"][1] <= hy + 0.15
                    and hx - 0.01 <= o["bbox"][0] <= right and NOTE_LINE.match(o["text"])]
        if numbered:
            right = min(right, max(o["bbox"][2] for o in numbered) + 0.01)
        for o in lines:
            if o is hd or not (hy - 0.002 <= o["bbox"][1] <= hy + 0.15 and hx - 0.01 <= o["bbox"][0] <= right):
                continue
            if len(o["text"].strip()) > 45 or NOTE_LINE.match(o["text"]):
                out.add(id(o))
    return out


def _run_on(ln: dict, lines: list) -> bool:
    """The line continues the one right above it in its column, which ends mid-sentence (RUN_ON)."""
    x0, y0, _, y1 = ln["bbox"]
    h = max(y1 - y0, 1e-4)
    return any(0 < y0 - up["bbox"][1] <= 2.2 * h and abs(up["bbox"][0] - x0) < 2 * h and RUN_ON.search(up["text"])
               for up in lines if up is not ln)


def _glyph(ln: dict) -> bool:
    """A drawn shape the text reader returned as a letter: far taller than a line of text, or with no width at all."""
    x0, y0, x1, y1 = ln["bbox"]
    return (y1 - y0) > GLYPH_H or (x1 - x0) <= 0.0006


def _symbol_key_entry(ln: dict, lines: list) -> bool:
    """The title is one entry of a GRAPHIC SYMBOLS key (Coffee Shop Goshen T1.0: "PARTITION TYPE" names the hexagon, set under
    DETAIL NUMBER / SHEET NUMBER and over DOOR MARK): two or more symbol-key names in its column within a few rows."""
    x0, y0, x1, y1 = ln["bbox"]
    cy = (y0 + y1) / 2
    return sum(1 for o in lines if o is not ln and abs(o["bbox"][0] - x0) < 0.12
               and abs(_center(o["bbox"])[1] - cy) < 0.08 and SYMBOL_KEY.search(o["text"])) >= 2


def _spaced_text(ln: dict, lines: list, rows: bool = True, loose_ok: bool = False) -> bool:
    """One character of a word set letter by letter (Burlington A1.1: "W A L L  T Y P E" down the side of each table, a
    "R O O F  D E C K" note, the D / B / Z key of framing modifiers; a registration stamp's K E N T U C K Y): another lone
    character one character pitch away in its column, or two on its row. A number's row is not read (``rows`` False): a
    rotated note the reader broke into letters can run across a boxed type number's row (Burlington's 7)."""
    x0, y0, x1, y1 = ln["bbox"]
    h, w = max(y1 - y0, 1e-4), max(x1 - x0, 1e-4)
    cx, cy = _center(ln["bbox"])
    col = loose = row = 0
    for o in lines:
        if o is ln or len(o["text"].strip()) != 1:
            continue
        ox, oy = _center(o["bbox"])
        if abs(ox - cx) < 1.2 * h and 0.8 * h <= abs(oy - cy) <= 1.6 * h:
            col += 1        # letters of one word sit about a letter apart
        elif abs(ox - cx) < 1.2 * h and 1.6 * h < abs(oy - cy) <= 2.2 * h:
            loose += 1      # ...two apart: a stack of numbered bubbles (Publix A2.1's 6 / 7 / 8 / 9, each with its wall
                            # title beside it, ``loose_ok``) or a looser-set word
        elif rows and abs(oy - cy) < 0.8 * h and 0 < abs(ox - cx) <= 2.5 * max(w, h):
            row += 1
    return col >= 1 or (loose >= 1 and not loose_ok) or row >= 2


def _view_title(ti: dict, lines: list) -> bool:
    """The title is a drawing's view title (a restaurant plan (A9.0) "1 WALL TYPES / SCALE: 1\"=1'-0\"", Coffee Shop A1.0 "3 PARTITION TYPES /
    1/4\" = 1'-0\""): a scale line right under it and a lone view number on its row to its left. Its drawing sits ABOVE it;
    a block heading's content sits below."""
    x0, y0, x1, y1 = ti["bbox"]
    h = max(y1 - y0, 1e-4)
    return any(0 <= o["bbox"][1] - y1 <= 3 * h and abs(o["bbox"][0] - x0) < 0.05 and SCALE_LINE.search(o["text"])
               for o in lines if o is not ti)


def _digit_type(ln: dict, lines: list, titles: list) -> bool:
    """A bare number printed as a wall type: WALL TYPE(S) set right beside it (Burlington: the boxed 1..7 heading each
    table), or keynote codes on its row and nothing else (New Vista: boxed 1 and 2 among 061000.C06 / 092900.B21 under the
    plan sections). A view number left of a view title on its row, or a note's number beside its text, is neither."""
    cx, cy = _center(ln["bbox"])
    if _view_mark(ln, titles):
        return ""
    for t in titles:
        tx, ty = _center(t["bbox"])
        if abs(tx - cx) < 0.03 and abs(ty - cy) < 0.04:
            return "title"
    if _titled_bubble(ln, lines):
        return "bubble"         # a numbered diamond with its wall title beside it (Holiday Inn A-805: 6 "2 HR. SHAFT WALL")
    codes = any(KEYNOTE_CODE.match(o["text"].strip()) and abs(_center(o["bbox"])[1] - cy) < 0.012
                and abs(_center(o["bbox"])[0] - cx) < 0.12 for o in lines)
    prose = any(len(o["text"].strip()) > 30 and abs(_center(o["bbox"])[1] - cy) < 0.006
                and abs(_center(o["bbox"])[0] - cx) < 0.2 for o in lines)
    return "keynote" if codes and not prose else ""


def _norm(text: str) -> str:
    """A label line's text as the rules read it: upper case, a leading asterisk or bullet stripped ("**WALL TYPE A2", Town
    View G004). A "#" stays: "#C = CORRIDOR PARTITION" keys a tag's suffix (New Vista A-101), it names no type."""
    return re.sub(r"^[*•·\-–—\s]+", "", str(text or "").strip().upper())


def _zero_family(k: str, ln: dict, lines: list) -> bool:
    """A leading-zero code that is one of a row of digit-letter families ("1M", "1J", "0J": Mayflower A031's rated and
    non-rated partition families): two or more siblings of its shape on its row."""
    if not re.match(r"^0[A-Z]$", k):
        return False
    cy = _center(ln["bbox"])[1]
    return sum(1 for o in lines if o is not ln and re.match(r"^[1-9][A-Z]$", o["text"].strip().upper())
               and abs(_center(o["bbox"])[1] - cy) < 0.01) >= 2


def _view_captions(ti: dict, lines: list) -> set:
    """ids of the type captions set in one row right over a view title, in the view's lettering: two or more short codes
    (a number, a letter and number) of one height within a few rows above the title, each with a build-up line above it."""
    x0, y0, x1, y1 = ti["bbox"]
    cands = []
    for o in lines:
        t = _norm(o["text"])
        if not re.match(r"^(?:\d{1,2}|[A-Z]{1,2}\d{1,2}[A-Z]?|[A-Z]{1,2}-\d{1,2})$", t) or o is ti or _glyph(o) or t in BUBBLE_STOP:
            continue
        oy = _center(o["bbox"])[1]
        if not (o["bbox"][3] <= y0 + 0.006 and 0 < y0 - oy < 0.06 and o["bbox"][0] >= x0 - 0.03):
            continue
        oh = max(o["bbox"][3] - o["bbox"][1], 1e-4)
        if not _lone(o, lines) or any(p is not o and 0 <= p["bbox"][0] - o["bbox"][2] < 0.01
                                        and abs(_center(p["bbox"])[1] - oy) < 0.8 * oh for p in lines):
            continue            # a word of a caption, not a lone code
        cands.append(o)
    out = set()
    for o in cands:
        h, oy = o["bbox"][3] - o["bbox"][1], _center(o["bbox"])[1]
        row = [p for p in cands if abs(_center(p["bbox"])[1] - oy) < 0.01 and 0.7 * h <= p["bbox"][3] - p["bbox"][1] <= 1.4 * h]
        if len(row) < 2:
            continue
        built = any(_buildup_line(b["text"]) and o["bbox"][0] - 0.03 <= b["bbox"][0] <= o["bbox"][0] + 0.12
                    and 0 < oy - _center(b["bbox"])[1] < ABOVE_REACH for b in lines)
        if built:
            out.add(id(o))
    return out


def _view_mark(ln: dict, titles: list) -> bool:
    """The view's own number or letter, set just left of a legend's view title on its row ("1 WALL TYPES", a restaurant plan (A9.0);
    the stacked A / B / C details over "C SPECIAL INTERIOR PARTITION TYPES", New Vista A-101): never a type."""
    cy = _center(ln["bbox"])[1]
    return any(abs(_center(t["bbox"])[1] - cy) < 0.012 and 0 <= t["bbox"][0] - ln["bbox"][2] < 0.03 for t in titles)


SCALE_LINE = re.compile(r"\bSCALE\b|\d\s*(?:\"|'')\s*=\s*1'|N\.?T\.?S\.?", re.I)
# a legend's group heading ("TYPE "D" PARTIAL-HEIGHT WALLS" over D1..D7, a restaurant plan (A9.0)): names the group, builds nothing
GROUP_HEAD = re.compile(r"^\s*TYPE\s+[\"']?[A-Z0-9]{1,3}[\"']?\s+\S", re.I)
# a type named inside a caption ("... - TYPE A - 3-5/8\" METAL STUD ..."); gypsum's TYPE 'X' / 'C' and a parenthesised
# "(TYPE 1)" insulation grade are not types; the caption must speak of a wall, partition or studs
INLINE_TYPE = re.compile(r"(?<!\()\bTYPE\s+[\"']?(?!X\b|C\b)([A-Z0-9]{1,3})[\"']?\b(?!\s*\))")
INLINE_HOST = re.compile(r"\b(STUDS?|PARTITIONS?|WALLS?)\b", re.I)
NOTE_SENTENCE = re.compile(r"\b(SHALL|UNLESS|U\.?O\.?N\.?|REFER|DENOTES?|TYPICAL|PROVIDE|VERIFY)\b", re.I)   # a note about types, not an entry
INLINE_STOP = {"OF", "IS", "AS", "TO", "IN", "ON", "OR", "AND", "THE", "FOR", "PER", "AT", "BY"}                # "...TYPE OF THE WALL"


def _keynote_texts(ln: dict, lines: list) -> list:
    """The descriptions of the keynote codes on a label's row, from the sheet's own keynote list (the code, then its text
    to its right on the same row), as build-up lines; [] when the row has no codes or the sheet lists none."""
    cx, cy = _center(ln["bbox"])
    codes = {o["text"].strip() for o in lines if KEYNOTE_CODE.match(o["text"].strip())
             and abs(_center(o["bbox"])[1] - cy) < 0.012 and abs(_center(o["bbox"])[0] - cx) < 0.12}
    out = []
    for code in sorted(codes):
        for o in lines:
            if o["text"].strip() != code:
                continue
            oy = _center(o["bbox"])[1]
            right = [r for r in lines if r is not o and 0 <= r["bbox"][0] - o["bbox"][2] < 0.03
                     and abs(_center(r["bbox"])[1] - oy) < 0.004 and len(r["text"].strip()) > 8
                     and not KEYNOTE_CODE.match(r["text"].strip())]
            if right:
                out.append({"text": right[0]["text"], "bbox": right[0]["bbox"]})
                break
    return out


KEYNOTES_TITLE = re.compile(r"^\s*(?:(?:SHEET|PLAN|GENERAL|CONSTRUCTION)\s+)?KEY\s*NOTES?\s*:?\s*$", re.I)


def _keynote_number(ln: dict, lines: list) -> bool:
    """A bare number in a numbered note list: four or more numbers in a run (n, n+1, ...) stacked on its left edge, each with
    a sentence starting just right of it on its row."""
    def sentence_beside(o):
        cy = _center(o["bbox"])[1]
        return any(len(x["text"].strip()) > 15 and 0 <= x["bbox"][0] - o["bbox"][2] < 0.02 and abs(_center(x["bbox"])[1] - cy) < 0.004
                   for x in lines if x is not o)
    x0 = ln["bbox"][0]
    col = {}
    for o in lines:
        t = o["text"].strip()
        if t.isdigit() and len(t) <= 2 and abs(o["bbox"][0] - x0) < 0.004 and sentence_beside(o):
            col[int(t)] = o
    n = int(ln["text"].strip()) if ln["text"].strip().isdigit() else None
    if n is None or n not in col:
        return False
    lo = hi = n
    while lo - 1 in col:
        lo -= 1
    while hi + 1 in col:
        hi += 1
    return hi - lo + 1 >= 4


def legend_types(lines_by_sheet: dict, plan_codes: dict | None = None) -> dict | None:
    """{sheet, title, types: [{label, text, stud_in, spacing_in, board_sides, ours, ...}]} from the first sheet whose wall
    legend names types the plan tags (``plan_codes``: the plan's short tokens), else the first legend at all; None when no
    sheet prints one. ``lines_by_sheet``: sheet -> [{text, bbox}] (page fractions)."""
    import wall_types
    best = None
    plan_counts = plan_codes or {}
    for sheet, lines in lines_by_sheet.items():
        lines = [ln for ln in lines or [] if ln.get("text") and len(ln.get("bbox") or []) == 4]
        titles = [ln for ln in lines if LEGEND_TITLE.match(ln["text"]) and not _symbol_key_entry(ln, lines)]
        if not titles:
            continue
        noted = all(_run_on(ti, lines) for ti in titles)
        views = {id(ti): _view_title(ti, lines) for ti in titles}
        labels, beside, digit_how = [], {}, {}
        own = {}                # label -> the build-up its caption line gives ("A1 = 3 5/8\" MTL STUDS @ 16\" OC")
        notes_block = _note_block_lines(lines)
        # the captions set in a row right over a view title, in the view's own large lettering (Broadway A-601 "6 WALL
        # TYPES": 1, 3 and F1 under their sections; Horizon A100: W1..W4 over WALL TYPE LEGEND): the view's types, digits
        # and all, whatever height the legend's other labels have
        view_caps = set()
        for ti in titles:
            if views[id(ti)]:
                view_caps |= _view_captions(ti, lines)
        for ln in lines:
            t = _norm(ln["text"])
            if _glyph(ln) or _ul_design(ln, lines) or _example_entry(ln, lines) or _in_schedule(ln, lines) or _abbreviation_row(ln, lines):
                continue
            m = TYPE_LABEL.match(t)
            if id(ln) in view_caps:
                ks = [t]
                if DIGIT_LABEL.match(t):
                    digit_how[id(ln)] = "view"
            elif BUBBLE_LABEL.match(t):
                if _spaced_text(ln, lines) or _view_mark(ln, titles):
                    continue
                if len(t) == 2 and (t in BUBBLE_STOP or _code_table(ln, lines) or (not _lone(ln, lines) and re.search(r"[AEIOU]", t))):
                    continue    # a two-letter word of a caption; a vowelless code (CP, FP) stands even where the caption
                                # before it runs up to its bubble (Publix A2.1: "...MASONRY 12 INCH" then CP)
                titled = _titled_bubble(ln, lines)
                if not titled:
                    continue
                if len(t) == 2 and not any(re.search(r"\b(WALLS?|PARTITIONS?|PANELS?)\b", o["text"], re.I) for o in titled):
                    continue    # two letters need the wall named beside them ("CP COOLER PANEL"), not just a stud word
                ks = [t]
                beside[id(ln)] = titled
            elif DIGIT_LABEL.match(t):
                # a digit of a letter-spaced word or a broken dimension is never titled; stacked numbered bubbles each
                # with their wall title beside them are (Publix A2.1: 6 HAT CHANNEL / 7 Z FURRING / 8 METAL STUD, two rows apart)
                how = "" if _spaced_text(ln, lines, rows=False, loose_ok=bool(_titled_bubble(ln, lines))) else _digit_type(ln, lines, titles)
                if not how:
                    continue
                digit_how[id(ln)] = how
                ks = [t]
                notes = _keynote_texts(ln, lines) or _titled_bubble(ln, lines)
                if notes:
                    beside[id(ln)] = notes
            elif LEGEND_TITLE.match(t):
                continue
            elif m:
                ks = [next(g for g in m.groups() if g)]
            else:
                c = CAPTION_LABELS.match(t)
                inl = INLINE_TYPE.search(t) if not c else None
                if (inl and INLINE_HOST.search(t) and len(t) <= 90 and not NOTE_SENTENCE.search(t)
                        and not GROUP_HEAD.match(t) and inl.group(1) not in INLINE_STOP):
                    # a hatch legend that names the type inside its caption (My Salon Suite A1.1 Wall Legend: "INTERIOR
                    # WALL WITH INSULATION - TYPE A - 3-5/8\" METAL STUD - SEE DETAIL A1"); never gypsum's TYPE 'X'
                    ks = [inl.group(1)]
                    own.setdefault(ks[0], t)
                elif not c or not (CAPTION_NAME.search(c.group(3)) or (c.group(2).startswith("=") and _buildup_line(c.group(3)))):
                    continue
                else:
                    ks = re.split(r"\s*(?:,|&|\bAND\b)\s*", c.group(1))
                    if c.group(2).startswith("=") and len(ks) == 1:
                        own.setdefault(ks[0], c.group(3))
            for k in ks:
                if _never_type(k) and not _zero_family(k, ln, lines):
                    continue        # a door or room number ("100A", live 2026-10-19 Coffee Shop A-1.0), a fire rating
                                    # ("1HR", Krieg DeVault A001's tag key), an R-value, a leading zero: never a type
                                    # (unless its row names its siblings 1M, 1J: Mayflower A031's 0J non-rated partition)
                # near a title, and on the title's own side: a drawing sits above its view title (a restaurant plan (A9.0): the
                # fastener notes and blocking details half a page under "1 WALL TYPES" are not types); a block
                # heading's content sits below it or a legend's height above it (Joplin G-111: the circled letters
                # 0.27 of the page over "PARTITION TYPE"), never half a page up (New Vista A-101: the plan's TA-03
                # accessory tags 0.5 of the page above INTERIOR PARTITION TYPES)
                cx, cy = _center(ln["bbox"])
                if any(abs(cx - _center(ti["bbox"])[0]) < 0.45 and abs(cy - _center(ti["bbox"])[1]) < 0.75
                       and (cy <= _center(ti["bbox"])[1] + 0.04 if views[id(ti)] else cy >= _center(ti["bbox"])[1] - 0.35)
                       for ti in titles):
                    labels.append((k, ln))
        dbg = __import__("os").environ.get("FA_LEGEND_DBG")
        if dbg:
            print(f"DBG legend {sheet}: {len(labels)} label lines near a title: {[(k, round(ln['bbox'][1], 3), round(ln['bbox'][3] - ln['bbox'][1], 4)) for k, ln in labels]}")
        # a drawn fragment the reader returned as a short label (Burlington A1.1: hatch bits as "D", "8" beside the
        # tables; a restaurant plan (A9.0): a tall symbol as "11I"): well under, or well over, the height of the legend's own labels
        if any(DIGIT_LABEL.match(k) for k, _ in labels):
            # a number and the suffix letters set as a column head over it (Publix A2.1: B / BB / F / G / I / P / S head the
            # suffix matrix, "1B" / "1BB" / "1F" the worked examples under them): the suffix is a modifier, not a type
            labels = [(k, ln) for k, ln in labels if DIGIT_LABEL.match(k) or not (k[0].isdigit() and _suffix_headed(k, ln, lines))]
        median = 0.0
        if len(labels) >= 3:
            # ...the legend's own labels are the height cluster set out as a grid (rows or columns of three or more) with
            # titles or captions beside them (Everett Station A-0.0: the WF diamonds over the abbreviation list's small
            # codes; Publix A2.1: eleven captioned hexagons among a page of marks; Mayflower A031: 1M / 1J / 0J against the
            # callout key's small B / P / M); a tie goes to the taller lettering (keys and plan marks are set small)
            median = _legend_height(labels, lines, beside, view_caps)
            if dbg:
                print(f"DBG legend {sheet}: label height {median:.4f}, dropping {[(k, round(ln['bbox'][3] - ln['bbox'][1], 4)) for k, ln in labels if id(ln) not in view_caps and not 0.7 * median <= ln['bbox'][3] - ln['bbox'][1] <= 1.5 * median]}")
            labels = [(k, ln) for k, ln in labels if id(ln) in view_caps or 0.7 * median <= ln["bbox"][3] - ln["bbox"][1] <= 1.5 * median]
        # a numbered legend explains its plan tags as parts (Burlington: "4D-3" = type 4, to Deck, 3-5/8" studs, set in
        # the key beside the tables): with bare numbers read as the types, a label that starts with one is a composed tag
        if any(DIGIT_LABEL.match(k) for k, _ in labels):
            # ...a composed tag has a separator or a size in it ("4D-3"); "7A" beside "8" is a lettered variant of type 7
            # (Holiday Inn A-805: 1A..1D, 6, 7A..7C, 8)
            labels = [(k, ln) for k, ln in labels if DIGIT_LABEL.match(k) or not (k[0].isdigit() and ("-" in k or len(k) > 3))]
        # detail and section bubbles repeat one caption along a row of details (a restaurant plan (A9.0): nine "A" callouts, each over
        # WALL FRAMING & SHEATHING AS SCHEDULED); a type's bubble is captioned once
        cap = collections.Counter(" ".join(o["text"] for o in beside[id(ln)]).upper() for k, ln in labels if id(ln) in beside)
        labels = [(k, ln) for k, ln in labels if id(ln) not in beside or cap[" ".join(o["text"] for o in beside[id(ln)]).upper()] < 3]
        # a legend laid out in columns wider than a title's reach (a restaurant plan (A9.0): TYPE "A" / "C" / "D" / "F" groups across the
        # view, F1..F5 half a page from "WALL TYPES"): a label on an accepted label's row with its caption beside it
        # ...or in an accepted label's column (Holiday Inn A-805: 1A..1D over 7A..7C, the view title with its scale line
        # unread half a page under them); the grid grows row by row and column by column until nothing else aligns
        for _ in range(4):
            rows = [_center(ln["bbox"])[1] for _, ln in labels]
            cols = [ln["bbox"][0] for _, ln in labels]
            taken = {id(ln) for _, ln in labels}
            grew = False
            for ln in lines:
                t = ln["text"].strip().upper()
                m = TYPE_LABEL.match(t)
                digit = DIGIT_LABEL.match(t) and _titled_bubble(ln, lines) and not _spaced_text(ln, lines, rows=False)
                if (not (m or digit) or id(ln) in taken or _glyph(ln) or _never_type(t) or _ul_design(ln, lines) or _example_entry(ln, lines)
                        or _in_schedule(ln, lines) or _abbreviation_row(ln, lines)):
                    continue
                if len(labels) >= 3 and not (0.7 * median <= ln["bbox"][3] - ln["bbox"][1] <= 1.5 * median):
                    continue    # the grid grows in the legend's own lettering (Publix A2.1: the DOOR SCHEDULE's MEN-1 /
                                # WOMEN-1 rows aligned under the hexagons' column are not its)
                cy = _center(ln["bbox"])[1]
                aligned = any(abs(cy - ry) < 0.004 for ry in rows) or any(abs(ln["bbox"][0] - cx0) < 0.004 for cx0 in cols)
                # its caption beside it: a build-up line or the type's name on its row or the row under (Holiday Inn
                # A-805: "1 HR WALL PARTITION" then "2x6 STUDS PER STRUCTURAL" beside 11A)
                if aligned and any(
                        (_buildup_line(o["text"]) or CAPTION_NAME.search(o["text"])) and 0 <= o["bbox"][0] - ln["bbox"][2] < 0.03
                        and -0.01 < _center(o["bbox"])[1] - cy < 0.014 for o in lines):
                    labels.append((next(g for g in m.groups() if g) if m else t, ln))
                    taken.add(id(ln))
                    grew = True
                    if digit:
                        digit_how[id(ln)] = "bubble"
                        titled = _titled_bubble(ln, lines)
                        if titled:
                            beside[id(ln)] = titled
            if not grew:
                break
        if any(DIGIT_LABEL.match(k) for k, _ in labels):      # the grid may have grown onto the tag key's "4D-3"
            labels = [(k, ln) for k, ln in labels if DIGIT_LABEL.match(k) or not (k[0].isdigit() and ("-" in k or len(k) > 3))]
            labels = [(k, ln) for k, ln in labels if DIGIT_LABEL.match(k) or not (k[0].isdigit() and _suffix_headed(k, ln, lines))]
        # a legend that names its types by letter codes (Penske A-101: WT-1..WT-12) numbers its details and notes, not
        # its types: a bare number read only off a title beside it is a detail bubble there. Holiday Inn's 6 / 8 / 12
        # stand among 7A / 10B, number-led codes, and stay
        if sum(1 for k, _ in labels if re.match(r"^[A-Z]{1,3}-?\d", k)) >= 3:
            labels = [(k, ln) for k, ln in labels if digit_how.get(id(ln)) != "bubble"]
        if plan_codes is not None:
            labels = [(k, ln) for k, ln in labels if k in plan_codes]
        if any(DIGIT_LABEL.match(k) for k, _ in labels) and any(KEYNOTES_TITLE.match(o["text"]) for o in lines):
            # a numbered KEY NOTES list beside an untagged hatch legend is not the legend (a restaurant plan (A1.0) 2026-12-03:
            # keynotes 1, 2, 3, 9, 18, 20, 22 read as the WALL TYPES, whose three swatches carry no tag at all)
            # ...and the same numbers' bubbles out on the plan
            keyed = {ln["text"].strip() for ln in lines if ln["text"].strip().isdigit() and _keynote_number(ln, lines)}
            labels = [(k, ln) for k, ln in labels if not (DIGIT_LABEL.match(k) and k in keyed)]
        if not labels:
            continue
        # one entry per label: the occurrence in the legend's own column (three or more labels share its left edge), else
        # the one nearest a title. A tag on a plan on the same sheet can sit as near the title as the legend's label
        # (Bank A-1.1: SS-6-BR on the plan, 0.38 of the page from WALL LEGEND; the legend's own SS-6-BR 0.38 too)
        per_col = collections.defaultdict(set)
        for k, ln in labels:
            per_col[round(ln["bbox"][0] / 0.005)].add(k)
        top = max(per_col.items(), key=lambda kv: len(kv[1]), default=(None, set()))
        col = {top[0]} if len(top[1]) >= 3 else set()      # the one left edge most distinct labels share
        first: dict = {}
        for k, ln in labels:
            d = min(math.dist(_center(ln["bbox"]), _center(ti["bbox"])) for ti in titles)
            d -= 10.0 if round(ln["bbox"][0] / 0.005) in col else 0.0
            # the legend's own occurrence has its caption beside it; the same tag over a section's dimension string
            # ("6 1/4\" (1A,C)", Holiday Inn A-805) or on a plan does not
            cy = _center(ln["bbox"])[1]
            if any((_buildup_line(o["text"]) or CAPTION_NAME.search(o["text"])) and 0 <= o["bbox"][0] - ln["bbox"][2] < 0.03
                   and -0.004 < _center(o["bbox"])[1] - cy < 0.014 for o in lines):
                d -= 20.0
            if re.match(r"(?:WALL\s+)?TYPE\b", _norm(ln["text"])) or id(ln) in view_caps:
                d -= 30.0           # the legend writes "WALL TYPE - Z" once; a note's or a plan's bare Z is not the entry
            if k not in first or d < first[k][0]:
                first[k] = (d, ln)
        if __import__("os").environ.get("FA_LEGEND_DBG"):
            print(f"DBG legend {sheet}: titles={[(t['text'], [round(v, 3) for v in t['bbox']], views[id(t)]) for t in titles]}")
            for k, (d, ln) in sorted(first.items(), key=lambda kv: kv[1][1]["bbox"][1]):
                print(f"DBG   label {k:<6} at ({_center(ln['bbox'])[0]:.3f},{_center(ln['bbox'])[1]:.3f}) d={d:.2f} line={ln['text']!r}")
        # a letters-only code that prefixes two or more numbered labels is the scheme's prefix, not a type (Everett
        # Station A-0.0: "WF  WOOD STUD FULL-HEIGHT" in the ASSEMBLY TYPE PREFIXES key, WF1..WF4 the types)
        prefixes = {k for k in first if k.isalpha() and sum(1 for k2 in first if k2 != k and k2.startswith(k) and any(c.isdigit() for c in k2)) >= 2}
        for k in prefixes:
            first.pop(k, None)
        # a sheet reference ("A300", "S301") describes nothing and is dropped at the end; it must not claim the build-up
        # lines under it on the way (Horizon A100: the plan's S301 over the legend's sections took W1's notes)
        heads = sorted(((ln["bbox"], k) for k, (_, ln) in first.items() if not SHEET_REF.match(k)), key=lambda x: (x[0][1], x[0][0]))
        # a label written as the caption under its section ("WALL TYPE - A" / "STANDARD WALL", Amazon PIN2 A-601): its
        # build-up is the section above it, and the lines under it are the next row's sections
        captioned = {k for k, (_, ln) in first.items() if re.match(r"(?:WALL\s+)?TYPE\b", _norm(ln["text"])) or id(ln) in view_caps}
        desc = collections.defaultdict(list)
        for ln in lines:
            if not _buildup_line(ln["text"]) or id(ln) in notes_block:
                continue
            cx, cy = _center(ln["bbox"])
            # the label on its row just left of it, else the nearest label above it in its column (a legend reads label,
            # then its build-up). Nearest by row first, then by the gap to the label's left edge: a legend set in several
            # columns (a restaurant plan (A9.0): A1..A6 | C1..C4 | D1..D7 on the same rows) keeps each caption with its own column's
            # label, not with the first label of the row. A caption row between the label and the line (Town View G004:
            # the WALL TYPE B.. captions under the A row's sections) closes the label's reach: the line is the next row's
            # ...never a line of another key's block to the right (Mayflower A031: the PARTITION MODIFIER LEGEND's lines
            # 0.14 right of the 0J family sit under their own heading, not under 0J)
            above = [(round((cy - h[1]) / 0.006), (ln["bbox"][0] - h[0]) if ln["bbox"][0] >= h[0] else 1 + h[0] - ln["bbox"][0], k)
                     for h, k in heads if k not in captioned and h[1] <= cy + 0.004
                     and h[0] - 0.02 <= ln["bbox"][0] <= h[0] + ABOVE_COL and cy - h[1] < 0.2
                     and not _other_block(ln, h, lines)
                     and not any(k2 in captioned and h[1] + 0.01 < h2[1] < cy and abs(h2[0] - ln["bbox"][0]) < 0.12 for h2, k2 in heads)]
            if above:
                desc[min(above)[2]].append(ln)
        # a captioned label's own subtitle, the line right under its caption ("**WALL TYPE A2" / "SIM BUT WITHOUT BATT
        # INSULATION", Town View G004): its, before the row below reaches up for its sections. A subtitle alone builds
        # nothing (Amazon PIN2's Z, defined by the note that tags it, stays textless)
        subtitles = set()
        for h, k in heads:
            if k not in captioned:
                continue
            for ln in lines:
                if (0 <= ln["bbox"][1] - h[3] < 0.012 and abs(ln["bbox"][0] - h[0]) < 0.04 and len(ln["text"].strip()) > 3
                        and not TYPE_LABEL.match(_norm(ln["text"])) and not re.match(r"(?:WALL\s+)?TYPE\b", _norm(ln["text"]))
                        and not any(ln in v for v in desc.values())):
                    desc[k].append(ln)
                    subtitles.add(id(ln))
        # a legend that draws the build-up ABOVE its label (Restaurant A001: the section, its notes, then "A1" under it): a
        # label with nothing under it takes the wall-ish lines above it in its own column, each line once (My Salon
        # Suite A1.1: sixteen keynote tags were all handed the same note)
        claimed = {id(ln) for v in desc.values() for ln in v}
        # ...and only in a legend that writes every build-up that way: a label with nothing under it in a legend whose
        # other labels are captioned (My Salon Suite A1.1: a keynote tag F1 beside a Wall Legend of captioned A and B)
        # is a tag that happens to be near, not a type whose text sits above
        def built(k):       # the label has build-up lines of its own (a subtitle alone is not one)
            return any(id(o) not in subtitles for o in desc.get(k, []))
        captioned_below = any(built(k) or k in own or id(ln) in beside for k, (_, ln) in first.items())
        # ...except a whole row of labels with nothing under them and sections drawn over them (Everett Station A-0.0:
        # WF1..WF4 under their sections, the WF1a / WF2a variants captioned below them): that row is the legend's own
        section_rows = set()
        for h, k in heads:
            if built(k) or k in own:
                continue            # a bubble's title beside it (Little Caesars: "NON-RATED") names it; its section still builds it
            mates = [k2 for h2, k2 in heads if abs(h2[1] - h[1]) < 0.01]
            # three or more labels on the row, two or more lines of build-up drawn over this one (one over a masonry
            # section in a row of four or more): a row of sections, not a few plan tags beside the legend (New Vista
            # A-101's C / H view letters, My Salon Suite's G1 keynote)
            over = sum(1 for o in lines if _buildup_line(o["text"]) and id(o) not in claimed and id(o) not in notes_block
                       and h[0] - 0.02 <= o["bbox"][0] <= h[0] + ABOVE_COL and 0 < h[1] - _center(o["bbox"])[1] < ABOVE_REACH)
            if len(mates) >= 3 and (over >= 2 or (over >= 1 and len(mates) >= 4)):
                section_rows.add(k)
        for h, k in heads:
            if built(k) or (captioned_below and k not in captioned and k not in section_rows):
                continue
            # its own column: to the next label on its row, else ABOVE_COL (Amazon PIN2 A-601: seven sections 0.07
            # apart). A caption under its section owns the section's whole width: half way to the labels either side
            # (notes hang off both faces of the drawn wall)
            row = sorted(h2[0] for h2, k2 in heads if k2 != k and abs(h2[1] - h[1]) < 0.01)
            nxt = next((x for x in row if x > h[0] + 0.01), None)
            prv = next((x for x in reversed(row) if x < h[0] - 0.01), None)
            right = (nxt - 0.005) if nxt else h[0] + ABOVE_COL
            left = h[0] - 0.02
            if k in captioned:
                width = (nxt - h[0]) if nxt else (h[0] - prv) if prv else ABOVE_COL
                left, right = h[0] - width / 2, h[0] + width / 2
            # ...and never past a described label's row above it in its column: the lines over that row are its
            above_rows = [h2[1] for h2, k2 in heads if k2 != k and built(k2) and h2[1] < h[1] - 0.01 and left <= h2[0] <= right]
            floor_y = max(above_rows) + 0.01 if above_rows else h[1] - ABOVE_REACH
            for ln in lines:
                cx, cy = _center(ln["bbox"])
                if (id(ln) not in claimed and id(ln) not in notes_block and _buildup_line(ln["text"])
                        and left <= ln["bbox"][0] <= right and max(floor_y, h[1] - ABOVE_REACH) < cy < h[1]):
                    desc[k].append(ln)
                    claimed.add(id(ln))
        for k, (_, ln) in first.items():     # a bubble's title beside it is the type's own name and build-up
            desc[k] = beside.get(id(ln), []) + [d for d in desc.get(k, []) if d not in beside.get(id(ln), [])]
        # a variant set right under its base type in the base's column ("WF1" over "WF1a ADD SOUND ATTENUATION BATT",
        # Everett Station A-0.0; "WALL TYPE A1" over "**WALL TYPE A2 SIM BUT WITHOUT BATT INSULATION", Town View G004):
        # the base's build-up, then its own words
        for k, (_, ln) in sorted(first.items(), key=lambda kv: kv[1][1]["bbox"][1]):      # bases before their variants
            own_text = " ".join(o["text"] for o in desc.get(k, []) if id(o) not in subtitles)
            if SHEET_REF.match(k) or (own_text and WALL_BUILD.search(own_text) and not (len(k) > 1 and k[-1].isalpha() and k[:-1][-1:].isdigit())):
                continue
            bx, by = ln["bbox"][0], ln["bbox"][1]
            # the base: named in the variant (WF1 in WF1a), or the caption right over a textless caption (both "WALL TYPE")
            bases = [(by - ln2["bbox"][1], k2) for k2, (_, ln2) in first.items() if k2 != k and desc.get(k2)
                     and abs(ln2["bbox"][0] - bx) < 0.03 and 0 < by - ln2["bbox"][1] < (0.16 if k.startswith(k2) else 0.08)
                     and ((k.startswith(k2) and len(k) == len(k2) + 1) or (not own_text and k in captioned and k2 in captioned))]
            if bases:
                base = min(bases)[1]
                extra = [o for o in lines if o is not ln and abs(o["bbox"][0] - bx) < 0.04 and 0 <= o["bbox"][1] - ln["bbox"][3] < 0.03
                         and len(o["text"].strip()) > 3 and not TYPE_LABEL.match(_norm(o["text"]))] if not desc.get(k) else []
                desc[k] = list(desc[base]) + [o for o in desc.get(k, []) if o not in desc[base]] + extra
        types = []
        described = {_prefix(k) for h, k in heads if desc.get(k) or k in own}     # letter groups with a build-up read
        label_ids = {id(ln) for _, ln in first.values()}
        for h, k in heads:
            # a size the reader broke before its fraction ("3" / "-" / "1/2\" WOOD STUDS", Town View G004): the fragments
            # ending right where the line starts, on its row, lead it; never a label (a bubble's "1" before "METAL STUD")
            parts = []
            for ln in sorted(desc.get(k, []), key=lambda ln: ln["bbox"][1]):
                lcy = _center(ln["bbox"])[1]
                frags = sorted((o for o in lines if o is not ln and id(o) not in label_ids and re.match(r"^[\d-]{1,2}$", o["text"].strip())
                                and 0 <= ln["bbox"][0] - o["bbox"][2] < 0.006 and abs(_center(o["bbox"])[1] - lcy) < 0.004), key=lambda o: o["bbox"][0])
                lead = frags
                while lead and lead[0]["bbox"][0] > ln["bbox"][0] - 0.02:
                    more = [o for o in lines if o is not ln and o not in lead and re.match(r"^[\d-]{1,2}$", o["text"].strip())
                            and 0 <= lead[0]["bbox"][0] - o["bbox"][2] < 0.006 and abs(_center(o["bbox"])[1] - lcy) < 0.004]
                    if not more:
                        break
                    lead = sorted(more, key=lambda o: o["bbox"][0]) + lead
                parts.append(" ".join(o["text"].strip() for o in lead) + (" " if lead else "") + ln["text"])
            text = " ".join(parts)
            if k in own and own[k] not in text.upper():
                text = (own[k] + " " + text).strip()
            if all(id(o) in subtitles for o in desc.get(k, [])) and k not in own:
                text = ""       # a subtitle alone ("DEFINED BY NOTE") is no build-up
            if not text and (plan_codes is None or plan_counts.get(k, 0) < 2):
                if dbg:
                    print(f"DBG   drop {k}: no build-up")
                continue        # no build-up under it and not tagged on the plan: a door mark, a sheet or detail reference
            if not text and MARK_LIKE.match(k) and described and _prefix(k) not in described and not _wall_word_near(k, lines):
                continue        # printed twice or more on the plan but described nowhere, no described type shares its
                                # letters and no line of the legend sheet names it beside a wall word: a door / window /
                                # section mark (Yorktown A-1: "D19" and "D27" door marks and the "C-1" / "C-2" section cuts
                                # read as wall types beside P1..P13; 30 LF was framed as "D19"). Highline A7.01's "R1 1 Hour
                                # Rated Fire Partition" caption keeps R1.
            near = min(titles, key=lambda ti: math.dist(_center(ti["bbox"]), _center(h)))["text"].upper()
            facts = wall_types.describe(text or k)
            facts["side"] = "exterior" if "EXTERIOR" in near else "interior" if "INTERIOR" in near else None
            if not facts.get("board_sides"):
                # a legend that lists each board layer instead of saying "each side" (Bank: "5/8 GYPSUM BOARD" once
                # per face): one side per listed layer, two at most
                facts["board_sides"] = min(2, len(re.findall(r"GYP\w*\.?\s*(?:BOARD|BD)|\bGWB\b|GYPSUM", text.upper())))
            facts["existing"] = wall_types.is_existing(text)      # an existing / by-others assembly: never framed
            types.append({"label": k, "text": text[:400], **facts})
        types = _not_door_marks(types)
        if not types:
            continue
        score = len(types) + (100 if plan_codes else 0) + (0 if noted else 1000)
        if best is None or score > best[0]:
            best = (score, {"sheet": sheet, "title": titles[0]["text"], "types": types})
    return best[1] if best else None


# a WALL TYPE SCHEDULE that builds each tag from parts (LongHorn conversion A1.2): a circled STUD TYPE ("4", "6", "EX"), a
# boxed sheathing letter per side ("a", "f") and an optional modifier ("48" = a 48" partial-height wall, "BL" blocking),
# each part listed in its own section of the schedule. The framing type is the stud type; the parts printed beside it are
# what make a bare "4" on the plan a wall tag and not a keynote, a grid bubble or a dimension.
SCHEDULE_TITLE = re.compile(r"^\s*(?:WALL|PARTITION)\s+(?:TYPES?\s+)?SCHEDULE\s*:?\s*$", re.I)
STUD_HEAD = re.compile(r"^\s*(?:WALL\s+)?(?:STUD|FRAMING)\s+TYPES?\s*:?\s*$", re.I)
PART_HEAD = re.compile(r"^\s*(?:(?:INTERIOR|EXTERIOR)\s+)?(?:SHEATHING|BOARD|FINISH|LAYER|SKIN)\s+TYPES?\s*:?\s*$"
                       r"|^\s*MODIFIERS?\s*:?\s*$", re.I)
ROW_CODE = re.compile(r"^\s*([A-Za-z0-9]{1,3}(?:/[0-9]{1,2})?)\s*$")
NOMINAL = {"2": 1.5, "3": 2.5, "4": 3.5, "6": 5.5, "8": 7.25, "10": 9.25, "12": 11.25}
PART_REACH = 2.0               # a part's centre within this many tag heights of the stud code's centre: one composite tag


def _section_rows(head: dict, lines: list, stop_y: float) -> list[tuple]:
    """[(code, code line, row text)]: the short codes down the left edge of a schedule section, each with the text printed
    right of it on its row, from under ``head`` to ``stop_y`` (the next section's head)."""
    x0, y0 = head["bbox"][0], head["bbox"][3]
    rows = []
    for ln in lines:
        m = ROW_CODE.match(ln["text"])
        b = ln["bbox"]
        if not m or not (x0 - 0.01 <= b[0] <= x0 + 0.03 and y0 - 0.001 < b[1] < stop_y):
            continue
        h, cy = max(b[3] - b[1], 1e-4), _center(b)[1]
        right = sorted((o for o in lines if o is not ln and b[2] <= o["bbox"][0] <= b[2] + 0.04
                        and abs(_center(o["bbox"])[1] - cy) <= max(0.75 * h, 0.003)), key=lambda o: o["bbox"][0])
        text = " ".join(o["text"].strip() for o in right)
        rows.append((m.group(1).upper(), ln, text))
    return rows


def _nominal_stud(text: str) -> float | None:
    """Dimensional lumber's actual depth: "2 X 4 WOOD STUDS" -> 3.5 in."""
    m = re.search(r"\b2\s*[Xx]\s*(\d{1,2})\b", text or "")
    return NOMINAL.get(m.group(1)) if m else None


def stud_schedule(lines_by_sheet: dict) -> dict | None:
    """{sheet, title, types, parts, area} from a wall type schedule that lists STUD TYPES apart from the sheathing and
    modifiers its tags combine with them; ``parts``: the sheathing and modifier codes (upper case), ``area``: the
    schedule's own extent (page fractions), whose diagram and rows are no tags on a wall. None when no sheet prints one."""
    import wall_types
    for sheet, lines in (lines_by_sheet or {}).items():
        lines = [ln for ln in lines or [] if ln.get("text") and len(ln.get("bbox") or []) == 4]
        titles = [ln for ln in lines if SCHEDULE_TITLE.match(ln["text"]) or LEGEND_TITLE.match(ln["text"])]
        heads = [ln for ln in lines if STUD_HEAD.match(ln["text"])]
        if not titles or not heads:
            continue
        head = min(heads, key=lambda h: min(math.dist(_center(h["bbox"]), _center(t["bbox"])) for t in titles))
        title = min(titles, key=lambda t: math.dist(_center(head["bbox"]), _center(t["bbox"])))
        if math.dist(_center(head["bbox"]), _center(title["bbox"])) > 0.3:
            continue
        parts_heads = sorted((ln for ln in lines if PART_HEAD.match(ln["text"]) and abs(ln["bbox"][0] - head["bbox"][0]) < 0.02
                              and ln["bbox"][1] > head["bbox"][1]), key=lambda ln: ln["bbox"][1])
        stop = parts_heads[0]["bbox"][1] if parts_heads else head["bbox"][1] + 0.15
        types = []
        for code, ln, text in _section_rows(head, lines, stop):
            if not text or not (WALLISH.search(text) or wall_types.NOT_OURS.search(text) or re.search(r"\bSTUDS?\b", text, re.I)):
                continue
            facts = wall_types.describe(text)
            facts["stud_in"] = facts.get("stud_in") or _nominal_stud(text)
            if facts["stud_in"]:
                facts["stud_sizes"] = facts.get("stud_sizes") or [facts["stud_in"]]
            facts["spacing_in"] = facts.get("spacing_in") or 16.0
            facts["board_sides"] = facts.get("board_sides") or 2    # side A's sheathing both faces unless side B shown
            facts["side"] = "exterior" if EXTERIOR_TEXT.search(text) else None
            facts["existing"] = wall_types.is_existing(text)
            types.append({"label": code, "text": (text + "; sheathing per tag (schedule's side A / side B letters)")[:400],
                          "_bbox": ln["bbox"], **facts})
        if len({t["label"] for t in types}) < 2:
            continue
        parts, boxes = set(), [title["bbox"], head["bbox"]] + [t.pop("_bbox") for t in types]
        for i, ph in enumerate(parts_heads):
            nxt = parts_heads[i + 1]["bbox"][1] if i + 1 < len(parts_heads) else ph["bbox"][1] + 0.15
            for code, ln, text in _section_rows(ph, lines, nxt):
                if text:
                    parts.add(code)
                    boxes.append(ln["bbox"])
            boxes.append(ph["bbox"])
        area = [min(b[0] for b in boxes) - 0.01, min(b[1] for b in boxes) - 0.005,
                max(b[2] for b in boxes) + 0.15, max(b[3] for b in boxes) + 0.01]
        return {"sheet": sheet, "title": title["text"].strip(), "types": types, "parts": parts, "area": area}
    return None


def composite_tags(tags: list[dict], lines: list[dict], legend: dict, fx: float, fy: float) -> list[dict]:
    """A schedule's bare stud code ("4", "EX") is a wall tag only with one of its parts (a sheathing letter, a modifier)
    printed right beside it, and never inside the schedule itself; a tag's modifier rides on it (``parts``)."""
    parts = legend.get("parts") or set()
    area = legend.get("area")
    near = [(ln, str(ln.get("text") or "").strip().upper()) for ln in lines or [] if len(ln.get("bbox") or []) == 4]
    near = [(ln, t) for ln, t in near if t in parts]
    out = []
    for tg in tags:
        b = tg["bbox"]
        cx, cy = _center(b)
        if area and area[0] <= cx <= area[2] and area[1] <= cy <= area[3]:
            continue
        h = max(b[3] - b[1], 1e-4)
        mine = [t for ln, t in near if math.dist(_center(ln["bbox"]), (cx, cy)) <= PART_REACH * h]
        if mine:
            out.append({**tg, "parts": sorted(set(mine))})
    return out


# ── 2. walls ────────────────────────────────────────────────────────────────────────────────────────────────────────
def wall_faces(source_dir, sheet_id: str, ft_per_pt: float):
    """(vertical faces, horizontal faces, fx, fy) from wall_boxes.wall_lines over the sheet's four tiles; None when the
    sheet has no readable linework (a scan) or no scale."""
    import sheet_image
    import wall_boxes
    if not ft_per_pt:
        return None
    tiles = []
    try:
        for i in range(2):
            for j in range(2):
                crop = (max(0.0, i / 2 - 0.02), max(0.0, j / 2 - 0.02), min(1.0, (i + 1) / 2 + 0.02), min(1.0, (j + 1) / 2 + 0.02))
                d = sheet_image.extract_sheet_vectors(source_dir, sheet_id, crop=crop)
                d["ft_per_pt"] = ft_per_pt
                tiles.append(d)
        mv, mh, fx, fy, meta = wall_boxes.wall_lines(tiles)
    except (FileNotFoundError, IndexError, ValueError, OSError):
        return None
    if meta.get("status") or not (mv or mh):
        return None
    return mv, mh, fx, fy


DOUBLE_FT = (0.22, 1.25)       # a thin-line wall: two parallel lines 2.6" to 15" apart (2x4 + board, 3-5/8" + board, 8" CMU)
DOUBLE_OVERLAP_FT = 1.5
PATTERN_TOL = 0.12             # a line with a like line at the same spacing on its other side is one of a pattern's lines
AXIS_TOL_FT = 0.08              # a stroke this far off level or plumb end to end is still straight (wall_boxes' tolerance:
                                # live 2026-10-20, Bank A-1.1's 112 wall is 0.013 ft off level over 8 ft)
EDGE_FRAC = 0.03               # lines this close to the page edge, or longer than EDGE_LONG of it, are the sheet's border
EDGE_LONG = 0.8


# A dimension's tick: a short straight slash at 30-60 degrees whose middle sits on the dimension line where an extension
# line crosses it. A stroke with a tick on it at (or just short of) one of its ends is a dimension or extension line,
# never a wall face. Live 2026-10-19, Restaurant A110: the extension lines of every 8" wall dimension are two strokes 8"
# apart, read as the A1 exterior wall running out past the building to the dimension strings above and right of it;
# AU A2.0 the same at each 3-5/8" partition dimension. Paper sizes, in points: a tick is drawn the same at any scale.
TICK_PT = (1.5, 14.0)           # a tick's length (a 1/8" slash is 9 pt)
TICK_ON_PT = 1.0                # its middle this close to the stroke's line
TICK_END_PT = 12.0              # ...within this of the stroke's end (an extension line overshoots its dimension line)
TICK_PAST_PT = 1.5              # a tick sits where two lines cross, one running on past the other by this much
TICK_SAME_PT = 1.2              # slashes this close and alike are one tick (the two sides of a tick drawn as a bar)
TICK_CROWD_PT = 10.0            # a slash with TICK_CROWD_N or more like slashes this near is hatch (Bank's brick
TICK_CROWD_N = 2                # piers: 8 pt slashes 4 pt apart); a dimension chain's ticks sit a dimension apart
TICK_FACED = 0.8               # a ticked line with a parallel face this much of both lengths beside it is a wall
TICK_POCHE = 0.15              # ...unless this much of it is a grey poche's edge (an existing wall)
TICK_TIP_PT = 0.3               # a slash with an end this close to a line ends on it (hatch is clipped to its band)


def _tick_marks(segs, flags, white, ft_per_pt: float):
    """[(x, y, slope degrees, length)] in feet: the sheet's candidate dimension ticks by their middles. A tick is one
    slash, or two half slashes drawn outward from the crossing (Restaurant A110: two 3 pt halves meeting on the line), whose
    shared end is then its middle. Slashes that come in a crowd (TICK_CROWD_N or more alike within TICK_CROWD_PT) are
    hatch: brick, earth or insulation."""
    import numpy as np
    if not len(segs):
        return np.zeros((0, 4))
    d = segs[:, 2:] - segs[:, :2]
    n_pt = np.hypot(d[:, 0], d[:, 1]) / ft_per_pt
    ang = np.degrees(np.arctan2(np.abs(d[:, 1]), np.abs(d[:, 0]) + 1e-12))
    slant = (ang >= 30) & (ang <= 60) & ((flags & 3) == 0) & ~white
    half = np.flatnonzero(slant & (n_pt >= TICK_PT[0] / 2) & (n_pt <= TICK_PT[1] / 2))
    q = ft_per_pt * 0.25
    ends = collections.defaultdict(list)
    for k in half:
        for e, o in ((segs[k, :2], segs[k, 2:]), (segs[k, 2:], segs[k, :2])):
            ends[(round(e[0] / q), round(e[1] / q))].append((k, e, o - e))
    pts, halved = [], set()
    for group in ends.values():
        for i in range(len(group)):
            for j in range(i + 1, len(group)):
                (ki, e, u), (kj, _, v) = group[i], group[j]
                if ki != kj and np.dot(u, v) < -0.9 * np.linalg.norm(u) * np.linalg.norm(v):   # opposite ways: one slash
                    pts.append((e[0], e[1], math.degrees(math.atan2(u[1], u[0])) % 180, 2 * float(np.linalg.norm(u))))
                    halved |= {ki, kj}
    pts += [((segs[k, 0] + segs[k, 2]) / 2, (segs[k, 1] + segs[k, 3]) / 2,
             math.degrees(math.atan2(d[k, 1], d[k, 0])) % 180, float(np.hypot(d[k, 0], d[k, 1])))
            for k in np.flatnonzero(slant & (n_pt >= TICK_PT[0]) & (n_pt <= TICK_PT[1])) if k not in halved]
    # one tick drawn as a thin filled bar has two long sides (AU A2.0: 7 pt sides 0.8 pt apart): one slash
    uniq, same, seen = [], TICK_SAME_PT * ft_per_pt, collections.defaultdict(list)
    for p in pts:
        gx, gy = int(p[0] // same), int(p[1] // same)
        if not any(math.hypot(u[0] - p[0], u[1] - p[1]) <= same and abs(u[2] - p[2]) <= 3
                   for i in (-1, 0, 1) for j in (-1, 0, 1) for u in seen.get((gx + i, gy + j), ())):
            seen[(gx, gy)].append(p)
            uniq.append(p)
    cell = TICK_CROWD_PT * ft_per_pt
    grid = collections.defaultdict(list)
    for p in uniq:
        grid[(int(p[0] // cell), int(p[1] // cell))].append(p)
    out = []
    for x, y, a, n in uniq:
        gx, gy = int(x // cell), int(y // cell)
        # hatch: the same slash again and again (same slope, same length), not a fraction bar or a letter beside a tick
        near = sum(1 for i in (-1, 0, 1) for j in (-1, 0, 1) for (x2, y2, a2, n2) in grid.get((gx + i, gy + j), ())
                   if 0 < math.hypot(x2 - x, y2 - y) <= cell and abs(a2 - a) <= 3 and abs(n2 - n) <= 0.2 * n)
        if near < TICK_CROWD_N:
            out.append((x, y, a, n))
    return np.asarray(out, dtype=float).reshape(-1, 4)


def _on(lines: list, c: float, along: float, tol: float, past: float = 0.0) -> bool:
    """A line of ``lines`` (sorted (c, lo, hi)) reaches the point at ``c`` across, ``along`` along it (within tol), or
    with ``past`` runs on beyond it by that much both ways."""
    import bisect
    k = bisect.bisect_left(lines, (c - tol,))
    while k < len(lines) and lines[k][0] <= c + tol:
        if (lines[k][1] - tol <= along <= lines[k][2] + tol) if not past else \
                (lines[k][1] <= along - past and lines[k][2] >= along + past):
            return True
        k += 1
    return False


DASH_GAP_FT = (0.25, 2.0)       # a dashed or centre line's gaps: even, and shorter than any door
DASH_EVEN_FT = 0.15
DASH_MAX_FT = 6.0              # ...and its dashes short (a wall's face broken by doors runs on far longer)
DASH_MIN_PIECES = 3


def _dash_pieces(lines: list) -> set:
    """The pieces of dashed lines among one axis's joined strokes (c, lo, hi), sorted: three or more on one line, the
    gaps between them even and short. A dashed line is a ceiling, soffit, centre or hidden line, never a wall's face
    (Office AE-100: a centre line 3 pt inside the 200.14/200.13 wall paired with its face as a second, thinner wall,
    and the two merged into one too thick to frame)"""
    rows = collections.defaultdict(list)
    for l in lines:
        rows[l[0]].append(l)
    out = set()
    for row in rows.values():
        row.sort(key=lambda l: l[1])
        i = 0
        while i < len(row) - 1:
            j = i
            gaps = []
            if row[i][2] - row[i][1] > DASH_MAX_FT:
                i += 1
                continue
            while j + 1 < len(row) and row[j + 1][2] - row[j + 1][1] <= DASH_MAX_FT:
                g = row[j + 1][1] - row[j][2]
                if not (DASH_GAP_FT[0] <= g <= DASH_GAP_FT[1]) or (gaps and abs(g - gaps[0]) > DASH_EVEN_FT):
                    break
                gaps.append(g)
                j += 1
            if j - i + 1 >= DASH_MIN_PIECES:
                out.update(row[i:j + 1])
            i = max(j, i + 1)
    return out


def _slant_faces(slant: list) -> list:
    """the long angled strokes that are a skewed wall's faces: a parallel partner a wall's thickness away (DOUBLE_FT)
    overlapping it, and never at 45 degrees, where hatch runs (Jefferson Barracks A-401's CMU hatch)"""
    out = []
    for i, (x0, y0, x1, y1) in enumerate(slant):
        L = math.hypot(x1 - x0, y1 - y0)
        ux, uy = (x1 - x0) / L, (y1 - y0) / L
        ang = math.degrees(math.atan2(abs(uy), abs(ux)))
        if abs(ang - 45.0) <= 4.0:
            continue
        for j, (a0, b0, a1, b1) in enumerate(slant):
            if j == i:
                continue
            Lb = math.hypot(a1 - a0, b1 - b0)
            if abs(ux * (b1 - b0) / Lb - uy * (a1 - a0) / Lb) > 0.03:
                continue
            off = abs((a0 - x0) * -uy + (b0 - y0) * ux)
            t0, t1 = sorted(((a0 - x0) * ux + (b0 - y0) * uy, (a1 - x0) * ux + (b1 - y0) * uy))
            if DOUBLE_FT[0] <= off <= DOUBLE_FT[1] and min(L, t1) - max(0.0, t0) >= 0.5 * min(L, Lb):
                out.append((x0, y0, x1, y1))
                break
    return out


def page_lines(source_dir, sheet_id: str, fx: float, fy: float, ft_per_pt: float | None = None) -> dict:
    """{"h": [(c, lo, hi)], "v": [...]} in feet: the sheet's straight axis-aligned strokes (no arcs, clips or white masks),
    collinear touching pieces joined, the sheet's border left out; with ``ft_per_pt``, dimension and extension lines
    (a tick at an end, TICK_*) left out too: they are never a wall's face."""
    import glazing
    segs, flags, _, lum = glazing.segments_lum(source_dir, sheet_id, (0.0, 0.0, 1.0, 1.0), fx, fy)
    white = lum >= glazing.WHITE_LUM
    grey = [tuple(x) for x in segs[((flags & 4) > 0) & (lum >= EXISTING_LUM[0]) & (lum < EXISTING_LUM[1])].tolist()]
    ticks = _tick_marks(segs, flags, white, ft_per_pt) if ft_per_pt else None
    raw = {"h": collections.defaultdict(list), "v": collections.defaultdict(list)}
    fine = {"h": collections.defaultdict(list), "v": collections.defaultdict(list)}     # every stroke, short ones too
    slant = []
    for (x0, y0, x1, y1), f, wh in zip(segs.tolist(), flags.tolist(), white.tolist()):
        if f & 3 or wh:
            continue
        if abs(y1 - y0) <= AXIS_TOL_FT and abs(x1 - x0) > abs(y1 - y0):
            fine["h"][round((y0 + y1) / 2 / 0.02)].append((min(x0, x1), max(x0, x1)))
        elif abs(x1 - x0) <= AXIS_TOL_FT and abs(y1 - y0) > abs(x1 - x0):
            fine["v"][round((x0 + x1) / 2 / 0.02)].append((min(y0, y1), max(y0, y1)))
        if abs(y1 - y0) <= AXIS_TOL_FT and abs(x1 - x0) >= 0.4:
            axis, c, lo, hi, span, cmax = "h", (y0 + y1) / 2, min(x0, x1), max(x0, x1), fx, fy
        elif abs(x1 - x0) <= AXIS_TOL_FT and abs(y1 - y0) >= 0.4:
            axis, c, lo, hi, span, cmax = "v", (x0 + x1) / 2, min(y0, y1), max(y0, y1), fy, fx
        else:
            if math.hypot(x1 - x0, y1 - y0) >= LONG_WALL_FT:
                slant.append((x0, y0, x1, y1))      # a skewed wall's face: walls butting it end there
            continue
        if hi - lo > EDGE_LONG * span or c < EDGE_FRAC * cmax or c > (1 - EDGE_FRAC) * cmax:
            continue
        raw[axis][round(c / 0.02)].append((lo, hi))
    def joined(rows, gap):
        lines = []
        for key, ivs in rows.items():
            ivs.sort()
            cur = list(ivs[0])
            for a, b in ivs[1:]:
                if a <= cur[1] + gap:
                    cur[1] = max(cur[1], b)
                else:
                    lines.append((key * 0.02, cur[0], cur[1]))
                    cur = [a, b]
            lines.append((key * 0.02, cur[0], cur[1]))
        return sorted(lines)
    out, every = {}, {}
    # short strokes joined only where they touch: a door jamb's line across a stud wall's end, drawn in pieces between
    # its layer lines, shorter than the strokes read here (Challis A101: 7.1 pt, in 0.9 / 5.3 / 0.9 pt pieces)
    out["fine"] = {axis: joined(rows, 0.01) for axis, rows in fine.items()}
    for axis, rows in raw.items():
        every[axis] = joined(rows, 0.1)
        dashes = _dash_pieces(every[axis])
        out[axis] = [l for l in every[axis] if l[2] - l[1] >= MIN_RUN_FT and l not in dashes]
    if ticks is not None and len(ticks):
        on, end = TICK_ON_PT * ft_per_pt, TICK_END_PT * ft_per_pt
        past, tip = TICK_PAST_PT * ft_per_pt, TICK_TIP_PT * ft_per_pt

        def tick(x, y, a, n):
            """A slash on a crossing of a dimension line and an extension line. A slash whose own ends stop on lines is
            hatch clipped to a band, and one with no crossing under it is hatch too (Bank A-1.1's brick veneer:
            8 pt slashes, their middles on the veneer's middle line, their ends on its faces)."""
            dx, dy = n / 2 * math.cos(math.radians(a)), n / 2 * math.sin(math.radians(a))
            if any(_on(every["h"], ey, ex, tip) or _on(every["v"], ex, ey, tip)
                   for ex, ey in ((x + dx, y + dy), (x - dx, y - dy))):
                return False
            return (_on(every["h"], y, x, on, past) and _on(every["v"], x, y, on)) or \
                (_on(every["h"], y, x, on) and _on(every["v"], x, y, on, past))
        ticks = ticks[[tick(*t) for t in ticks.tolist()]]
        for axis in ("h", "v"):
            along, across = (ticks[:, 0], ticks[:, 1]) if axis == "h" else (ticks[:, 1], ticks[:, 0])
            order = across.argsort()
            acr, alg = across[order], along[order]

            def dimension(c, lo, hi):
                i, j = acr.searchsorted(c - on), acr.searchsorted(c + on, side="right")
                a = alg[i:j]
                return bool((((a >= lo - on) & (a <= lo + end)) | ((a >= hi - end) & (a <= hi + on))).any())
            dim = [dimension(*l) for l in out[axis]]
            kept = sorted(l for l, d in zip(out[axis], dim) if not d)

            def faced(c, lo, hi):
                """A parallel kept face a wall's thickness away along nearly all of it: a wall face that a dimension's
                tick lands on near its end (Yorktown A1: the P8 wall's north face, ticked 5 pt from its corner)."""
                import bisect
                k = bisect.bisect_left(kept, (c - DOUBLE_FT[1],))
                while k < len(kept) and kept[k][0] <= c + DOUBLE_FT[1]:
                    o = min(hi, kept[k][2]) - max(lo, kept[k][1])
                    if abs(kept[k][0] - c) >= DOUBLE_FT[0] and o >= TICK_FACED * max(hi - lo, kept[k][2] - kept[k][1]):
                        return True
                    k += 1
                return False

            def poche(c, lo, hi):
                """Part of the line is a grey fill's edge: an existing wall's face, which dimensions run to, joined
                with the infills drawn between its faces (Jefferson Barracks A-401: the east wall, 55 ft, a fifth grey)"""
                cov = 0.0
                for x0, y0, x1, y1 in grey:
                    a, b, e0, e1 = (y0, y1, x0, x1) if axis == "h" else (x0, x1, y0, y1)
                    if abs(a - c) < 0.08 and abs(b - c) < 0.08:
                        cov += max(0.0, min(hi, max(e0, e1)) - max(lo, min(e0, e1)))
                return cov >= TICK_POCHE * (hi - lo)
            out[axis] = [l for l, d in zip(out[axis], dim) if not d or (faced(*l) and not poche(*l))]
    out["slant"] = _slant_faces(slant)
    out["every"] = every
    return out


HALF_IN_FT = 0.03               # a line this far inside a wall's faces runs between them (a centre or rating line), not on one


def half_over(d: dict, walls: list[dict]) -> bool:
    """A thin pair with one line between a heavier-read wall's two faces and the other out past them, along most of it: a
    line inside that wall (its centre or rating line) paired with one beside it. Walls lie side by side, never half over
    each other (Challis A101: the 2-hour line down the vestibule wall's middle, paired with a slab line 9 pt outside it,
    merged with the real 12 pt wall into one 33 pt wall centred 11 pt off it)."""
    f0, f1 = d["c"] - d["t"] / 2, d["c"] + d["t"] / 2
    for h in walls:
        if h["axis"] != d["axis"] or min(d["a1"], h["a1"]) - max(d["a0"], h["a0"]) < 0.5 * (d["a1"] - d["a0"]):
            continue
        h0, h1 = h["c"] - h["t"] / 2 + HALF_IN_FT, h["c"] + h["t"] / 2 - HALF_IN_FT
        if h0 < f0 < h1 and f1 > h1 + 2 * HALF_IN_FT or h0 < f1 < h1 and f0 < h0 - 2 * HALF_IN_FT:
            return True
    return False


def double_line_walls(lines: list, axis: str) -> list[dict]:
    """Walls drawn as two thin parallel lines DOUBLE_FT apart along at least DOUBLE_OVERLAP_FT. A pair whose spacing repeats
    on the far side of either line (hatch, a tile grid, stair treads, a title block's rows) is a pattern, not a wall. A
    door leaf's sides are left out (Jefferson Barracks A-401: door 103's leaf, 4" off room 112's west wall, read with
    the wall's near face as the wall and the wall itself lost)."""
    import bisect
    cs = [l[0] for l in lines]
    lines = [l for l in lines if not door_leaf(lines, cs, *l)]
    cs = [l[0] for l in lines]

    def like_at(c, lo, hi, tol):
        k = bisect.bisect_left(cs, c - tol)
        while k < len(lines) and lines[k][0] <= c + tol:
            if min(hi, lines[k][2]) - max(lo, lines[k][1]) >= 0.5 * (hi - lo):
                return True
            k += 1
        return False
    taken = [[] for _ in lines]
    walls = []
    for i, (ci, li, hi_) in enumerate(lines):
        # every partner in range, the longest overlap first: a short line between a wall's faces (a jamb, a door frame)
        # must not stand in for the far face (live 2026-10-19, USDA A1.1: the conference room's west wall)
        cands = []
        k = bisect.bisect_left(cs, ci + DOUBLE_FT[0])
        while k < len(lines) and lines[k][0] <= ci + DOUBLE_FT[1]:
            cj, lj, hj = lines[k]
            lo, hi = max(li, lj), min(hi_, hj)
            if hi - lo >= DOUBLE_OVERLAP_FT:
                cands.append((-(hi - lo), cj - ci, k, lo, hi))
            k += 1
        for _, gap, k, lo, hi in sorted(cands):
            cj = lines[k][0]
            tol = max(0.03, PATTERN_TOL * gap)
            if like_at(ci - gap, lo, hi, tol) or like_at(cj + gap, lo, hi, tol):
                continue
            inner = sorted(lines[m][0] for m in range(i + 1, k)
                           if lines[m][0] > ci + 0.01 and min(hi, lines[m][2]) - max(lo, lines[m][1]) >= 0.8 * (hi - lo))
            if inner:
                steps = [b - a for a, b in zip([ci] + inner, inner + [cj])]
                if max(steps) - min(steps) <= max(0.03, PATTERN_TOL * gap):
                    continue        # full lines between at even steps: a pattern (hatch, treads), not a wall's layers
            for a, b in _intervals_minus(lo, hi, taken[i] + taken[k]):
                if b - a >= DOUBLE_OVERLAP_FT:
                    walls.append({"axis": axis, "c": (ci + cj) / 2, "a0": a, "a1": b, "t": gap, "double": True})
                    taken[i].append((a, b))
                    taken[k].append((a, b))
    return walls


# A wall is its TWO FACES. owner 2026-10-20: a run is wall only where two parallel strokes a wall thickness apart are
# both drawn along it (or the wall is a filled band, whose two edges are those strokes); a single line with nothing
# parallel at wall spacing is a grid, section, dimension or leader line. Live 2026-10-19: AU Associates A2.0 framed a
# full-height line down the corridor and a W02 run across Reception (a floor pattern's lines chained onto the wall beside
# them into one 39" "assembly" whose centreline crossed the room); Restaurant A110 framed A1 exterior runs on the dimension
# strings above and right of the building; Bank A-1.1 framed its grid and section lines. Every candidate, from
# every reader, is held to this against the sheet's own strokes.
WALL_FACES_FT = (2.0 / 12, 16.0 / 12)   # the two faces 2" (a furring, a chase lining) to 16" (CMU + veneer) apart
FACE_LINE_TOL_FT = 0.08        # a stroke this close to a face's line is that face
FACE_SLACK_FT = 0.15            # a face may sit this far outside the band its candidate claims (the readers round)
FACE_OVERLAP_FT = 0.5           # both faces drawn side by side along at least this much to count at all
FACE_DOOR_FT = 6.5              # a two-faced run broken by an opening this wide (a pair of 3'-0" doors and their frame,
                                # wall_boxes' door bridge) runs on through it: LF is gross through openings
LEAF_GAP_FT = (0.08, 0.2)       # a door leaf drawn open: a thin box, its two sides 1" to 2-3/8" apart (a 1-3/4" leaf)...
LEAF_FT = (2.0, 4.0)            # ...a door's width long, both sides ending together; neither side is a wall's face
LEAF_END_FT = 0.1               # (Lansing A101: each open leaf beside a grey existing wall's edge was framed as M60)


def door_leaf(lines: list, cs: list, c: float, lo: float, hi: float) -> bool:
    """The line (c, lo, hi) is one side of a lone thin box LEAF_* in size: an open door leaf. ``lines``: one orientation's
    strokes (c, lo, hi) sorted by c, ``cs`` their c. A wall piece between two doors drawn with a layer line is no leaf:
    its other face ends with it too."""
    import bisect
    if not LEAF_FT[0] <= hi - lo <= LEAF_FT[1]:
        return False
    k, near = bisect.bisect_left(cs, c - WALL_FACES_FT[1]), []
    while k < len(lines) and lines[k][0] <= c + WALL_FACES_FT[1]:
        o = lines[k]
        if abs(o[1] - lo) <= LEAF_END_FT and abs(o[2] - hi) <= LEAF_END_FT and abs(o[0] - c) > 0.01:
            near.append(abs(o[0] - c))
        k += 1
    return len(near) == 1 and LEAF_GAP_FT[0] <= near[0] <= LEAF_GAP_FT[1]


def _like_at(lines: list, cs: list, c: float, lo: float, hi: float, tol: float) -> bool:
    """A line at ``c`` (within tol) along at least half of lo..hi."""
    import bisect
    k = bisect.bisect_left(cs, c - tol)
    while k < len(lines) and lines[k][0] <= c + tol:
        if min(hi, lines[k][2]) - max(lo, lines[k][1]) >= 0.5 * (hi - lo):
            return True
        k += 1
    return False


def face_pairs(lines: list, c_lo: float, c_hi: float, a0: float, a1: float, cs: list | None = None) -> list[tuple]:
    """[(lo, hi, c1, c2)]: the stretches of a0..a1 where two strokes WALL_FACES_FT apart, both inside c_lo..c_hi, run side
    by side. ``lines``: one orientation's strokes (c, lo, hi) in feet, sorted by c. A pair whose spacing repeats beyond it
    on both sides, or twice on one side, is a pattern (a floor pattern, tile, treads, hatch), never a wall's faces; one
    repeat is allowed (a wall's third layer line, a wall beside it). A side of an open door leaf (LEAF_*) is no face."""
    import bisect
    cs = cs if cs is not None else [l[0] for l in lines]
    band = [lines[k] for k in range(bisect.bisect_left(cs, c_lo), bisect.bisect_right(cs, c_hi))
            if lines[k][2] > a0 and lines[k][1] < a1 and not door_leaf(lines, cs, *lines[k])]
    out = []
    for i, (c1, l1, h1) in enumerate(band):
        for c2, l2, h2 in band[i + 1:]:
            g = c2 - c1
            if not WALL_FACES_FT[0] <= g <= WALL_FACES_FT[1]:
                continue
            lo, hi = max(l1, l2, a0), min(h1, h2, a1)
            if hi - lo < FACE_OVERLAP_FT:
                continue
            tol = max(0.03, PATTERN_TOL * g)
            below, above = _like_at(lines, cs, c1 - g, lo, hi, tol), _like_at(lines, cs, c2 + g, lo, hi, tol)
            if (below and above) or (below and _like_at(lines, cs, c1 - 2 * g, lo, hi, tol)) or \
                    (above and _like_at(lines, cs, c2 + 2 * g, lo, hi, tol)):
                continue
            # lines between at even steps that also step on beyond the pair: every other line of a pattern
            inner = [l[0] for l in lines[bisect.bisect_right(cs, c1 + 0.01):bisect.bisect_left(cs, c2 - 0.01)]
                     if min(hi, l[2]) - max(lo, l[1]) >= 0.8 * (hi - lo)]
            if inner:
                steps = [b - a for a, b in zip([c1] + inner, inner + [c2])]
                st = sum(steps) / len(steps)
                if max(steps) - min(steps) <= max(0.03, PATTERN_TOL * st) and (
                        _like_at(lines, cs, c1 - st, lo, hi, tol) or _like_at(lines, cs, c2 + st, lo, hi, tol)):
                    continue
            out.append((lo, hi, c1, c2))
    return out


def two_faced(walls: list[dict], strokes: dict) -> list[dict]:
    """Each candidate wall cut to the stretches where its two faces are drawn (``face_pairs`` within its band), across
    door-sized breaks, and re-centred on the faces found there; nothing of it is left where no second face runs beside
    the line. ``strokes``: page_lines' {"h": [...], "v": [...]}."""
    cs = {ax: [l[0] for l in strokes.get(ax) or []] for ax in ("h", "v")}
    out = []
    for w in walls:
        lines = strokes.get(w["axis"]) or []
        pairs = face_pairs(lines, w["c"] - w["t"] / 2 - FACE_SLACK_FT, w["c"] + w["t"] / 2 + FACE_SLACK_FT,
                           w["a0"], w["a1"], cs.get(w["axis"]))
        pieces = []
        for lo, hi, _, _ in sorted(pairs):
            if pieces and lo <= pieces[-1][1] + FACE_DOOR_FT:
                if lo > pieces[-1][1] + 0.05:
                    pieces[-1][2].append((pieces[-1][1], lo))      # bridged: an opening or a wall teeing in
                pieces[-1][1] = max(pieces[-1][1], hi)
            else:
                pieces.append([lo, hi, []])
        for lo, hi, gaps in pieces:
            if hi - lo < MIN_RUN_FT:
                continue
            on = [p for p in pairs if p[1] > lo and p[0] < hi]
            f0, f1 = min(p[2] for p in on), max(p[3] for p in on)
            out.append(dict(w, c=(f0 + f1) / 2, t=f1 - f0, a0=lo, a1=hi, gaps=gaps))
    return out


def narrow_gaps(walls: list[dict], strokes: dict, evidence=None) -> None:
    """Each wall's breaks narrowed to where neither of its two face lines is drawn (_both_faces_open)."""
    cs = {ax: [l[0] for l in strokes.get(ax) or []] for ax in ("h", "v")}
    for w in walls:
        lines = strokes.get(w["axis"]) or []
        if not lines or not w.get("gaps"):
            continue
        faces = (w["c"] - w["t"] / 2, w["c"] + w["t"] / 2)
        tees = [o["c"] for o in walls if o["axis"] != w["axis"] and o["a0"] - 0.5 <= w["c"] <= o["a1"] + 0.5]
        out = []
        for g in w["gaps"]:
            across = _faces_drawn_across(lines, cs[w["axis"]], faces, g) if evidence is not None else False
            if across and not evidence.in_break(w["axis"], w["c"], w["t"], g[0], g[1], closing=across == "one"):
                continue                          # its faces drawn over it, no door or window in it: wall
            n = _both_faces_open(lines, cs[w["axis"]], faces, g)
            # only where a wall tees in on the stretch trimmed off: that face broke for the junction, not the door
            cut = [(g[0], n[0]), (n[1], g[1])]
            if n != g and any(any(lo - 0.3 <= c <= hi + 0.3 for c in tees) for lo, hi in cut if hi - lo > 0.05):
                out.append(n)
            else:
                out.append(g)
        w["gaps"] = out


FACE_ACROSS_SHARE = 0.6         # each face drawn over this much of a break: the wall runs on through it
FACE_ACROSS_ONE = 0.95          # ...or one face drawn over this much of it
ONE_FACE_MAX_FT = 2.4           # ...of a break narrower than this (no doorway is)


def _faces_drawn_across(lines: list, cs, faces, gap):
    """Both of a wall's faces drawn over most of a break bridged in it: the faces only stop for a moment where
    partitions meet them (JB A-401's Jan Cl 112: its north face broken for the toilet stalls' two lines, its south
    face unbroken), never a door or a window, which leaves at least one face open"""
    import bisect
    a, b = gap
    if b - a <= 0:
        return False
    shares = []
    for c in faces:
        cover = []
        for k in range(bisect.bisect_left(cs, c - FACE_LINE_TOL_FT), bisect.bisect_right(cs, c + FACE_LINE_TOL_FT)):
            _c, l, h = lines[k][:3]
            if h > a and l < b:
                cover.append([max(l, a), min(h, b)])
        shares.append(sum(hi - lo for lo, hi in _union(cover)) / (b - a))
    # ...or one face drawn right across it (its other face broken where stall partitions meet it): "one"
    if min(shares) >= FACE_ACROSS_SHARE:
        return "both"
    # (a break narrower than any doorway only: an overhead door drawn shut runs a line across a wide one)
    return "one" if max(shares) >= FACE_ACROSS_ONE and b - a < ONE_FACE_MAX_FT else False


def _both_faces_open(lines: list, cs, faces, gap):
    """A break bridged in a wall's face pair, narrowed to where NEITHER face is drawn: one face broken by a wall teeing
    in beside a door while the other runs on to the frame is wall, not opening (Office AE100's corridor 200C: D12-D14
    read 5.08 ft for 3.64). The longest stretch both faces leave open, when it is an opening's width; else the break."""
    import bisect
    a, b = gap
    cs = cs if cs is not None else [l[0] for l in lines]
    cover = []
    for c in faces:
        for k in range(bisect.bisect_left(cs, c - FACE_LINE_TOL_FT), bisect.bisect_right(cs, c + FACE_LINE_TOL_FT)):
            _c, l, h = lines[k][:3]
            # a face runs in from outside the break; a door leaf drawn inside it (Office' slider) is no face
            if h > a and l < b and (l < a - 0.02 or h > b + 0.02):
                cover.append([max(l, a), min(h, b)])
    if not cover:
        return gap
    free, at = [], a
    for lo, hi in _union(cover):
        if lo > at:
            free.append((at, lo))
        at = max(at, hi)
    if at < b:
        free.append((at, b))
    best = max(free, key=lambda f: f[1] - f[0], default=None)
    if best is None or best[1] - best[0] < OPENING_MIN_FT:
        return gap
    return best


SWING_CHORD_FT = 1.2             # a swing drawn as chords: each this long at most, so one arc's chords are never further apart
STUB_FT = 0.25                  # a wall's last piece beside a door: both faces drawn side by side this long at least ...
STUB_FACE_FT = 0.03             # ...and the piece across the door on the same two face lines to within this
STUB_CAP_FT = 0.04              # each closed at the door by a jamb line from face to face, its ends this close to them


def door_stub_walls(strokes: dict, evidence, walls: list[dict]) -> list[dict]:
    """Walls that are only a door and its two jambs: two short stubs (both faces drawn STUB_FT or more, each piece under
    MIN_RUN_FT) on one pair of face lines either side of a door-sized break (DOOR_MIN_FT .. FACE_DOOR_FT) that
    ``evidence`` (OpeningEvidence) shows a door or window in, the wall the stubs and the opening together; none where a
    read wall already runs. Too short for the readers' minimum stroke and run (Challis A101: I.T. 105's west wall, door
    105 between 11 pt stubs, and Mech 103's east wall, the door 103 pair between 7 pt stubs, both unread). Each stub's
    far end butts a read wall across (``walls``). The door is kept as the wall's break (``door_gaps``, a gap once the
    assemblies are merged)."""
    import bisect
    out = []
    for axis in ("h", "v"):
        lines = (strokes.get("fine") or {}).get(axis, [])
        cs = [l[0] for l in lines]
        caps = (strokes.get("fine") or {}).get("v" if axis == "h" else "h", [])
        ks = [l[0] for l in caps]

        def capped(c1, c2, at, inward):
            """a jamb line face to face across the stub's door end ``at`` or up to STUB_FT back from it (``inward``: the
            stub's direction from that end): the frame a door closes on. A line pairing a face with some other stroke has
            none; a door leaf drawn against the jamb runs on past the far face (Mech 103's pair)"""
            lo, hi = sorted((at - STUB_FACE_FT * inward, at + STUB_FT * inward))
            return any(abs(l[1] - c1) <= STUB_CAP_FT and abs(l[2] - c2) <= STUB_CAP_FT
                       for l in caps[bisect.bisect_left(ks, lo):bisect.bisect_right(ks, hi)])
        stubs = collections.defaultdict(list)     # face line c1 (rounded) -> [(c1, c2, lo, hi)]: both faces along lo..hi
        for i, (c1, l1, h1) in enumerate(lines):
            for k in range(bisect.bisect_left(cs, c1 + WALL_FACES_FT[0]), bisect.bisect_right(cs, c1 + WALL_FACES_FT[1])):
                c2, l2, h2 = lines[k]
                lo, hi = max(l1, l2), min(h1, h2)
                if STUB_FT <= hi - lo < MIN_RUN_FT:
                    stubs[round(c1 / STUB_FACE_FT)].append((c1, c2, lo, hi))
        cands = []
        for c1, c2, lo, hi in (s for v in stubs.values() for s in v):
            for d1, d2, lo2, hi2 in (s for b in (-1, 0, 1) for s in stubs.get(round(c1 / STUB_FACE_FT) + b, ())):
                if abs(d1 - c1) > STUB_FACE_FT or abs(d2 - c2) > STUB_FACE_FT or \
                        not DOOR_MIN_FT <= lo2 - hi <= FACE_DOOR_FT or not (capped(c1, c2, hi, -1) and capped(d1, d2, lo2, 1)):
                    continue
                c, t = (c1 + c2 + d1 + d2) / 4, (c2 - c1 + d2 - d1) / 2
                if any(w["axis"] == axis and abs(w["c"] - c) < (w["t"] + t) / 2 and w["a0"] < hi2 and w["a1"] > lo
                       for w in walls):
                    continue        # a door in a wall already read
                if not all(any(o["axis"] != axis and o["a0"] - END_STROKE_FT <= c <= o["a1"] + END_STROKE_FT and
                               abs(end - o["c"]) <= o["t"] / 2 + END_STROKE_FT for o in walls) for end in (lo, hi2)):
                    continue        # a wall between walls: each stub's far end butts one (a box round a room name
                                    # or a toilet partition's free end does not)
                if any(o["axis"] != axis and hi < o["c"] < lo2 and o["a0"] - END_STROKE_FT <= c <= o["a1"] + END_STROKE_FT
                       for o in walls):
                    continue        # a wall runs through the break: fixtures either side of a chase (Jefferson Barracks
                                    # A-401's back-to-back toilets), no door
                if evidence is not None and evidence(axis, c, t, hi, lo2):
                    cands.append({"axis": axis, "c": c, "t": t, "a0": lo, "a1": hi2, "door_gaps": [(hi, lo2)], "stub": True})
        # the thinnest first: a face paired past its wall's other face with some farther line is a wider copy of it
        for w in sorted(cands, key=lambda w: w["t"]):
            if not any(o["axis"] == axis and abs(o["c"] - w["c"]) < (o["t"] + w["t"]) / 2 and o["a0"] < w["a1"]
                       and o["a1"] > w["a0"] for o in out):
                out.append(w)
    return out


PIER_FACE_FT = 0.06              # a pier's faces lie on its wall's face lines to within this


def door_pier_ends(strokes: dict, evidence, walls: list[dict]) -> int:
    """A wall ending at a door whose far jamb is a short pier (both faces drawn STUB_FT .. MIN_RUN_FT, too short to be
    read) butting a wall across: the wall runs on through the door and the pier to that wall, the door its break
    (Office AE100's corridor 200C at door D15, a 1.1 ft pier to the 200D corner). ``walls`` are extended in place.
    -> how many ends were carried"""
    import bisect
    carried = 0
    used = set()
    for axis in ("h", "v"):
        lines = (strokes.get("fine") or {}).get(axis, [])
        cs = [l[0] for l in lines]
        stubs = []
        for c1, l1, h1 in lines:
            for k in range(bisect.bisect_left(cs, c1 + WALL_FACES_FT[0]), bisect.bisect_right(cs, c1 + WALL_FACES_FT[1])):
                c2, l2, h2 = lines[k]
                lo, hi = max(l1, l2), min(h1, h2)
                # a pier is a short piece of its own: both its face lines short, not the overlapping ends of long ones
                if STUB_FT <= hi - lo < MIN_RUN_FT and h1 - l1 < MIN_RUN_FT and h2 - l2 < MIN_RUN_FT:
                    stubs.append((c1, c2, lo, hi))
        across = [o for o in walls if o["axis"] != axis]
        along = [o for o in walls if o["axis"] == axis]
        for w in [w for w in walls if w["axis"] == axis]:
            f0, f1 = w["c"] - w["t"] / 2, w["c"] + w["t"] / 2
            for c1, c2, lo, hi in stubs:
                if abs(c1 - f0) > PIER_FACE_FT or abs(c2 - f1) > PIER_FACE_FT or (axis, c1, lo) in used:
                    continue
                for side in (-1, 1):
                    door = (hi, w["a0"]) if side < 0 else (w["a1"], lo)
                    far = lo if side < 0 else hi
                    if not DOOR_MIN_FT <= door[1] - door[0] <= FACE_DOOR_FT:
                        continue
                    if any(o is not w and abs(o["c"] - w["c"]) < (o["t"] + w["t"]) / 2 and o["a1"] > min(door[0], far)
                           and o["a0"] < max(door[1], far) for o in along):
                        continue            # the line is read on past the door already
                    if not any(o["a0"] - END_STROKE_FT <= w["c"] <= o["a1"] + END_STROKE_FT and
                               abs(far - o["c"]) <= o["t"] / 2 + END_STROKE_FT for o in across):
                        continue            # the pier butts no wall: a jamb's scrap, a casework end
                    if evidence is None or not evidence(axis, w["c"], w["t"], door[0], door[1]):
                        continue
                    used.add((axis, c1, lo))
                    w["gaps"] = list(w.get("gaps") or []) + [door]
                    if side < 0:
                        w["a0"] = far
                    else:
                        w["a1"] = far
                    carried += 1
    return carried


OPENING_MIN_FT = 1.5             # a bridged break narrower than this is a jamb or a joint, never a door or window
JOIN_THICK_FT = 0.15             # pieces of one wall line this close in thickness are one wall


class OpeningEvidence:
    """Whether the drawing shows a door or a window in a break of a wall's faces: a door swing (curved strokes off
    to one side of the break, within a door's reach) or glazing (strokes along the break between the faces). A break
    with neither is where a wall simply ends; it is never bridged as an opening."""

    def __init__(self, source_dir, sheet_id: str, fx: float, fy: float):
        import sheet_image
        self.curves, self.lines, self.chords = [], [], []
        self.arc_strokes = []                          # (x0, y0, x1, y1, is a curve): a swing's strokes, end to end
        try:
            v = sheet_image.extract_sheet_vectors(source_dir, sheet_id)
        except (FileNotFoundError, IndexError, ValueError, OSError):
            return
        segs, flags = v.get("segs") or [], v.get("flags") or []
        for i, fl in enumerate(flags):
            x0, y0, x1, y1 = segs[4 * i] * fx, segs[4 * i + 1] * fy, segs[4 * i + 2] * fx, segs[4 * i + 3] * fy
            L = math.hypot(x1 - x0, y1 - y0)
            if fl & sheet_image.SEG_CURVE:
                self.curves.append(((x0 + x1) / 2, (y0 + y1) / 2))
                self.arc_strokes.append((x0, y0, x1, y1, True))
            elif abs(y1 - y0) < 0.02 or abs(x1 - x0) < 0.02:
                self.lines.append((x0, y0, x1, y1))
            elif L <= SWING_CHORD_FT:
                # a swing drawn as a chain of short chords (Set E A101), not a curve: a short diagonal stroke
                self.chords.append(((x0 + x1) / 2, (y0 + y1) / 2))
                self.arc_strokes.append((x0, y0, x1, y1, False))

    def __call__(self, axis: str, c: float, t: float, lo: float, hi: float, slack: float = 0.3) -> bool:
        """``slack``: how far past the break's ends a swing may lie (a door's width is read inside its frame)"""
        width = hi - lo
        if width <= 0:
            return False
        reach = width + t + 0.5
        for x, y in self.curves:                       # a swing: the leaf's arc, off one side of the opening
            along, across = (x, y) if axis == "h" else (y, x)
            if lo - slack <= along <= hi + slack and 0.2 <= abs(across - c) <= reach:
                return True
        arc = []
        for x, y in self.chords:                       # ...or that arc drawn as short chords, spread across the door
            along, across = (x, y) if axis == "h" else (y, x)
            if lo - slack <= along <= hi + slack and 0.2 <= abs(across - c) <= reach:
                arc.append(along)
        # one arc: its chords follow on along the break with no hole longer than a chord; the ends of two swings off
        # perpendicular walls at either end of a break are no door in it (Lansing A101: doors 206/207's swings into
        # Corridor 205 bridged the returns across the corridor)
        arc.sort()
        start, best = 0, (0, 0.0)
        for i in range(1, len(arc) + 1):
            if i == len(arc) or arc[i] - arc[i - 1] > SWING_CHORD_FT:
                best = max(best, (i - start, arc[i - 1] - arc[start]), key=lambda b: b[1])
                start = i
        if best[0] >= 4 and best[1] >= 0.4 * width:
            return True
        glass = set()                                  # the lines' offsets: one line stroked twice is one line
        for x0, y0, x1, y1 in self.lines:              # a window: lines along the break, between the faces
            if axis == "h" and abs(y1 - y0) < 0.02:
                along0, along1, across = min(x0, x1), max(x0, x1), y0
            elif axis == "v" and abs(x1 - x0) < 0.02:
                along0, along1, across = min(y0, y1), max(y0, y1), x0
            else:
                continue
            if abs(across - c) <= t / 2 + 0.05 and min(hi, along1) - max(lo, along0) >= 0.6 * width:
                glass.add(round(across, 2))
        return len(glass) >= 2

    def in_break(self, axis: str, c: float, t: float, lo: float, hi: float, closing: bool = False) -> bool:
        """A door or a window drawn IN the break, not merely near it: a leaf's swing about a hinge at one end (or two
        leaves' about both ends), its strokes a leaf's width from the hinge and off the wall's band (its hatch is no
        swing), drawn as a curve or as chords end to end; or glazing, two lines strictly between the faces"""
        width = hi - lo
        if width <= 0:
            return False
        for h_along, R, far in ((lo, width, hi), (hi, width, lo), (lo, width / 2, (lo + hi) / 2),
                                (hi, width / 2, (lo + hi) / 2)):
            tol = max(0.2, 0.12 * R)
            curves, chords, closes = 0, [], False
            for x0, y0, x1, y1, curve in self.arc_strokes:
                ends = [(x0, y0), (x1, y1)] if axis == "h" else [(y0, x0), (y1, x1)]
                if all(abs(math.hypot(a - h_along, b - c) - R) <= tol for a, b in ends) and \
                        any(abs(b - c) >= 0.25 * R for _a, b in ends) and \
                        all(lo - 0.3 <= a <= hi + 0.3 for a, _b in ends) and \
                        all(abs(b - c) > t / 2 + 0.05 or abs(a - far) <= 0.3 for a, b in ends):
                    if curve:
                        curves += 1
                    else:
                        chords.append(ends)
                    # the arc runs from the leaf's open tip to where it closes, at the far jamb on the wall's line
                    closes = closes or any(abs(a - far) <= 0.35 and abs(b - c) <= t / 2 + 0.35 for a, b in ends)
            # ``closing``: the arc must reach the far jamb (a fixture's curve beside a break never does)
            if (closes or not closing) and (curves or _longest_chain(chords) >= 3):
                return True
        glass = []                                     # a slider's panels lie at two offsets, each half the width
        for x0, y0, x1, y1 in self.lines:
            if axis == "h" and abs(y1 - y0) < 0.02:
                along0, along1, across = min(x0, x1), max(x0, x1), y0
            elif axis == "v" and abs(x1 - x0) < 0.02:
                along0, along1, across = min(y0, y1), max(y0, y1), x0
            else:
                continue
            if abs(across - c) < t / 2 - 0.05 and min(hi, along1) > max(lo, along0):
                glass.append([max(lo, along0), min(hi, along1)])
        return len(glass) >= 2 and sum(b - a for a, b in _union(glass)) >= 0.6 * width


def _longest_chain(strokes: list) -> int:
    """the most strokes joined end to end (an arc drawn as chords); a wall's hatch crosses, it never chains"""
    parent = {}

    def find(k):
        while parent.setdefault(k, k) != k:
            parent[k] = parent[parent[k]]
            k = parent[k]
        return k
    key = lambda p: (round(p[0] / 0.03), round(p[1] / 0.03))
    for a, b in strokes:
        parent[find(key(a))] = find(key(b))
    size = collections.Counter(find(key(a)) for a, _b in strokes)
    return max(size.values(), default=0)


def _pen(p: dict) -> tuple:
    """a pen as the wall reader tells pens apart: width, colour and the drawing's layer (Buncombe A1.1: the new walls' 0.12
    pt stud lines on A-Wall-Stud, the existing modular's window sills and outer edge in the same 0.12 pt on A-Wind)"""
    return (p["width_pt"], p["colour"], p.get("layer") or "")


def _face_pens(page: dict, w: dict, fx: float, fy: float) -> collections.Counter:
    """pen (width, colour, layer) -> LF of the strokes drawn along this wall's band, parallel to it"""
    W, H = page["W"], page["H"]
    sx, sy = W / fx, H / fy                       # page points per foot
    out = collections.Counter()
    c, half = w["c"], w["t"] / 2 + 0.1
    for x0, y0, x1, y1, pen in page["segs"]:
        if w["axis"] == "h":
            if abs(y1 - y0) > 0.5:
                continue
            across, a0, a1 = (y0 + y1) / 2 / sy, min(x0, x1) / sx, max(x0, x1) / sx
        else:
            if abs(x1 - x0) > 0.5:
                continue
            across, a0, a1 = (x0 + x1) / 2 / sx, min(y0, y1) / sy, max(y0, y1) / sy
        if abs(across - c) <= half:
            ov = min(a1, w["a1"]) - max(a0, w["a0"])
            if ov > 0:
                out[_pen(page["pens"][pen])] += ov
    return out


def _framed(page: dict) -> dict:
    """linear_networks' page walk (points) in the frame extract_sheet_vectors serves (sheet_image.VIEW_ROTATION)"""
    import sheet_image
    rot = sheet_image.VIEW_ROTATION.get()
    if not rot:
        return page
    deg, cx, cy = rot
    segs = [(*_turn((x0, y0), deg, (cx, cy)), *_turn((x1, y1), deg, (cx, cy)), pen) for x0, y0, x1, y1, pen in page["segs"]]
    return dict(page, segs=segs)


def keep_wall_pens(source_dir, sheet_id: str, walls: list[dict], fx: float, fy: float) -> tuple[list[dict], int]:
    """Walls are drawn in the sheet's WALL pens: the pens of the walls its own tags point at (Set E A101: 1.2 pt and 0.48 pt
    black). An untagged 'wall' whose faces are drawn in none of them (a detail callout's bubble and divider, a leader, a
    dimension) is not wall linework and is left out (owner 2026-10-21: "filter out grid lines, dimension lines and
    floor-pattern lines by layer, line weight and dash"). With no tagged wall to learn from, every wall stays."""
    import linear_networks as ln
    from canvas_export import _parse_key
    tagged = [w for w in walls if w.get("type_from") == "tag"]
    try:
        name, page_no = _parse_key(sheet_id)
        page = _framed(ln.read_page(Path(source_dir) / Path(name).name, page_no))
    except (OSError, IndexError, ValueError):
        return walls, 0, None, None
    learn = tagged if len(tagged) >= 3 else walls
    wall_pens = collections.Counter()
    for w in learn:
        wall_pens.update(_face_pens(page, w, fx, fy))
    if not wall_pens:
        return walls, 0, None, page
    top = wall_pens.most_common(1)[0][1]
    pens = {p for p, lf in wall_pens.items() if lf >= 0.1 * top}
    if len(tagged) < 3:
        return walls, 0, {p[:2] for p in pens}, page   # pens learnt from every wall: nothing is dropped on them
    keep, dropped = [], 0
    for w in walls:
        if w.get("type_from") == "tag":
            keep.append(w)
            continue
        mine = _face_pens(page, w, fx, fy)
        total = sum(mine.values())
        on_pen = sum(lf for p, lf in mine.items() if p in pens)
        if total and on_pen < 0.5 * (w["a1"] - w["a0"]):
            dropped += 1
            continue
        keep.append(w)
    return keep, dropped, {p[:2] for p in pens}, page    # the readers after this one tell pens apart by width and colour


# a CAD set names each stroke's layer (AIA: discipline - major group - minor, "A-Wall-Intr", "A-Eqpm-Ktch"): a candidate
# wall drawn on equipment, furniture, casework, fixture or annotation layers is a kitchen line, a booth seat or a counter,
# never framing (LongHorn A1.2: the screened kitchen equipment rows read as 120 LF of 2x4 wall). Only on a sheet that
# layers its walls so; a set without layer names keeps every wall.
NON_WALL_MAJOR = {"EQPM", "EQUIP", "FURN", "CASE", "CSWK", "MILL", "FIXT", "FXTR", "APPL", "ANNO", "DIMS", "GRID",
                  "SYMB", "PATT", "HATC", "HTCH", "FLOR", "CLNG", "DETL", "IDEN", "TEXT", "SIGN"}
NON_WALL_DISCIPLINE = {"P", "M", "E", "Q", "F", "FP", "FA", "T", "L", "C"}
LAYER_SHARE = 0.6              # a wall this much of whose face strokes lie on such layers...
WALL_LAYER_SHARE = 0.2         # ...and under this much on a wall layer is not a wall


def _layer_kind(layer: str) -> str | None:
    """'wall', 'other' (equipment, furniture, a discipline that draws no walls) or None (unnamed, or no telling)."""
    parts = re.split(r"[-_ ]", str(layer or "").rsplit("|", 1)[-1].strip().upper())
    if len(parts) < 2 or not parts[0]:
        return None
    if parts[1] in ("WALL", "WALLS", "PRTN", "PART", "PARTN") or (len(parts) > 2 and parts[2] == "WALL"):
        return "wall"
    if parts[0] in NON_WALL_DISCIPLINE or parts[1] in NON_WALL_MAJOR:
        return "other"
    return None


def drop_off_layer(walls: list[dict], page: dict | None, fx: float, fy: float) -> tuple[list[dict], int]:
    """Walls whose faces are drawn on non-wall layers (equipment, furniture, casework, fixtures, annotation) left out, on a
    page whose strokes name wall layers; (kept, dropped)."""
    if not page or not any(_layer_kind(p.get("layer")) == "wall" for p in page.get("pens") or []):
        return walls, 0
    keep, dropped = [], 0
    for w in walls:
        mine = _face_pens(page, w, fx, fy)
        total = sum(mine.values())
        other = sum(lf for p, lf in mine.items() if _layer_kind(p[2]) == "other")
        wall = sum(lf for p, lf in mine.items() if _layer_kind(p[2]) == "wall")
        if total and other >= LAYER_SHARE * total and wall < WALL_LAYER_SHARE * total:
            dropped += 1
            continue
        keep.append(w)
    return keep, dropped


ANGLE_TOL_DEG = 2.0              # faces of one angled wall are parallel to within this
SQUARE_DEG = 3.0                 # a stroke this close to horizontal or vertical is read by the square readers
ANGLED_MIN_FT = 4.0              # shorter slanted pairs are door swings, symbols and hatch (Set E A101: a 3 ft pair at 116 deg)
SLANT_PIECE_FT = 0.1             # angled strokes this long count toward a dashed line's pattern (a face itself is 1 ft+)


def _in_band(p, w, slack: float) -> bool:
    """the point lies inside the square wall's band (its faces, ``slack`` beyond them) between its ends"""
    across, along = (p[1], p[0]) if w["axis"] == "h" else (p[0], p[1])
    return abs(across - w["c"]) <= w["t"] / 2 + slack and w["a0"] - slack <= along <= w["a1"] + slack


def angled_walls(page: dict, pens: set, fx: float, fy: float, square: list | None = None) -> list[dict]:
    """Walls not square to the sheet (owner 2026-10-21: "handle walls that aren't square to the sheet"): two parallel
    strokes in the sheet's wall pens, 2" to 16" apart (WALL_FACES_FT), overlapping along at least a foot, read as one
    wall on their shared centreline. Each stroke pairs with its nearest partner only, and collinear pieces of one wall
    line within a door's width are one wall. A pair lying inside one of the ``square`` walls' bands, end to end, is that
    wall's own fill: its triangles' diagonals (Buncombe A1.1's grey poche, painted as triangle pairs with hairline edges)."""
    if not pens or page is None:
        return []
    W, H = page["W"], page["H"]
    kx, ky = fx / W, fy / H                        # feet per page point
    strokes = []
    for x0, y0, x1, y1, pen in page["segs"]:
        p = page["pens"][pen]
        if (p["width_pt"], p["colour"]) not in pens:
            continue
        a, b = (x0 * kx, y0 * ky), (x1 * kx, y1 * ky)
        L = math.dist(a, b)
        if L < SLANT_PIECE_FT:
            continue
        ang = math.degrees(math.atan2(b[1] - a[1], b[0] - a[0])) % 180
        if min(ang % 90, 90 - ang % 90) <= SQUARE_DEG:
            continue
        strokes.append((ang, a, b, L))
    dashes = _slant_dashes(strokes)
    strokes = [s for k, s in enumerate(strokes) if s[3] >= 1.0 and k not in dashes]
    out, used = [], set()
    for i, (ang, a, b, L) in enumerate(strokes):
        if i in used:
            continue
        ux, uy = (b[0] - a[0]) / L, (b[1] - a[1]) / L
        nx, ny = -uy, ux
        best = None
        for j, (ang2, c, d, L2) in enumerate(strokes):
            if j == i or j in used or min(abs(ang - ang2), 180 - abs(ang - ang2)) > ANGLE_TOL_DEG:
                continue
            gap = abs((c[0] - a[0]) * nx + (c[1] - a[1]) * ny)
            if not WALL_FACES_FT[0] <= gap <= WALL_FACES_FT[1]:
                continue
            s0 = sorted(((c[0] - a[0]) * ux + (c[1] - a[1]) * uy, (d[0] - a[0]) * ux + (d[1] - a[1]) * uy))
            lo, hi = max(0.0, s0[0]), min(L, s0[1])
            if hi - lo >= 1.0 and (best is None or gap < best[0]):
                best = (gap, j, lo, hi, c)
        if best is None:
            continue
        gap, j, lo, hi, c = best
        used.update((i, j))
        side = (c[0] - a[0]) * nx + (c[1] - a[1]) * ny
        mx, my = a[0] + nx * side / 2, a[1] + ny * side / 2
        out.append({"axis": "a", "p0": (mx + ux * lo, my + uy * lo), "p1": (mx + ux * hi, my + uy * hi),
                    "t": gap, "ang": ang})
    # one wall line: collinear pieces (same angle, on one line) within a door's width
    merged = []
    for w in sorted(out, key=lambda w: (round(w["ang"]), w["p0"])):
        m = next((m for m in merged if min(abs(m["ang"] - w["ang"]), 180 - abs(m["ang"] - w["ang"])) <= ANGLE_TOL_DEG
                  and _seg_dist(w["p0"], m["p0"], m["p1"]) <= FACE_DOOR_FT and _line_off(m, w["p0"]) <= 0.3), None)
        if m:
            pts = [m["p0"], m["p1"], w["p0"], w["p1"]]
            ux, uy = math.cos(math.radians(m["ang"])), math.sin(math.radians(m["ang"]))
            pts.sort(key=lambda p: p[0] * ux + p[1] * uy)
            m["p0"], m["p1"] = pts[0], pts[-1]
        else:
            merged.append(dict(w))
    for w in merged:
        w["a0"], w["a1"] = 0.0, math.dist(w["p0"], w["p1"])
        w["c"] = 0.0
    return [w for w in merged if w["a1"] >= max(MIN_RUN_FT, ANGLED_MIN_FT)
            and not any(_in_band(w["p0"], q, LEADER_ON_FT) and _in_band(w["p1"], q, LEADER_ON_FT)
                        for q in square or () if q.get("axis") in ("h", "v"))]


SLANT_ROW_FT = 0.03              # angled strokes on one line to within this are pieces of one drawn line


def _slant_dashes(strokes: list) -> set:
    """The indices of the angled strokes (ang, a, b, L) that are pieces of a dashed line: the square readers' dash rule
    (_dash_pieces) applied along each angled line. Each stroke is measured along the direction of the longest stroke
    within ANGLE_TOL_DEG of it (a 1 ft dash's own angle is off by most of a degree). Garrett A-1.1: the rotated
    addition's dashed overhead and casework lines (1 ft and 4 ft dashes, 1 ft gaps, in a wall pen) paired with each
    other and with the exterior wall's inner face as 27 ft of false 'walls' across 226 and along the north wall."""
    refs, rows = [], collections.defaultdict(list)
    for k in sorted(range(len(strokes)), key=lambda k: -strokes[k][3]):
        ang, a, b, L = strokes[k]
        r = next((r for r in refs if min(abs(r - ang), 180 - abs(r - ang)) <= ANGLE_TOL_DEG), None)
        if r is None:
            refs.append(ang)
            r = ang
        ux, uy = math.cos(math.radians(r)), math.sin(math.radians(r))
        s0, s1 = sorted((a[0] * ux + a[1] * uy, b[0] * ux + b[1] * uy))
        rows[r].append(((a[0] + b[0]) / 2 * -uy + (a[1] + b[1]) / 2 * ux, s0, s1, k))
    pieces = []
    for r, row in rows.items():
        row.sort()
        line = 0
        for n, (c, s0, s1, k) in enumerate(row):
            if n and c - row[n - 1][0] > SLANT_ROW_FT:
                line += 1
            pieces.append(((r, line), s0, s1, k))
    return {p[3] for p in _dash_pieces(pieces)}


def _line_off(w, p) -> float:
    """distance of p from the infinite line through w"""
    (ax, ay), (bx, by) = w["p0"], w["p1"]
    L = math.dist((ax, ay), (bx, by)) or 1.0
    return abs((bx - ax) * (ay - p[1]) - (ax - p[0]) * (by - ay)) / L


def join_wall_lines(walls: list[dict], evidence=None, existing: list[dict] | None = None) -> list[dict]:
    """One wall per wall LINE: the pieces a door, a window or a wall teeing in breaks the faces into (Set E A101: the
    rooms' south wall came back as three runs, its doors left out) are joined across breaks up to FACE_DOOR_FT when
    they are one thickness, the breaks kept as gaps (openings_of tells a door or window from a junction); then each
    end runs on to the centreline of the wall it meets, so LF is centreline to centreline, the way it is framed, or to
    the near face of an ``existing`` wall (one that stays, not framed) it butts."""
    order = sorted(range(len(walls)), key=lambda k: (walls[k]["axis"], walls[k]["c"], walls[k]["a0"]))
    lines, cur = [], []
    for k in order:
        w = walls[k]
        if cur and (w["axis"] != walls[cur[-1]]["axis"] or
                    w["c"] - walls[cur[0]]["c"] > max(0.3, min(w["t"], walls[cur[0]]["t"]) / 2)):
            lines.append(cur)
            cur = []
        cur.append(k)
    if cur:
        lines.append(cur)
    out = []
    for idx in lines:
        idx.sort(key=lambda k: walls[k]["a0"])
        run = None
        for k in idx:
            w = walls[k]
            # a reader's thickness is noisy (an assembly merge can add a nearby line): one wall line across a break
            # when the pieces are within 60% of each other's thickness
            gap = w["a0"] - run["a1"] if run else None
            # ...but where a wall tees in and the thickness steps on both sides of it, steadily, the line changes
            # type there (Set E A101: S8B at Conference 105, S6B on at 101 past the wall between them)
            step = run is not None and abs(w["t"] - run["t"]) > max(STEP_FT, STEP_SHARE * min(w["t"], run["t"])) and \
                min(w["a1"] - w["a0"], run["a1"] - run["a0"]) >= STEP_RUN_FT and \
                _crossed(walls, w["axis"], w["c"], run["a1"] - 0.3, w["a0"] + 0.3)
            if run and not step and gap <= DOOR_RUN_FT and w.get("group") == run.get("group") and \
                    abs(w["t"] - run["t"]) <= max(JOIN_THICK_FT, 0.6 * min(w["t"], run["t"])) and \
                    (gap < OPENING_MIN_FT or _crossed(walls, w["axis"], w["c"], run["a1"], w["a0"]) or evidence is None
                     or evidence(w["axis"], w["c"], max(w["t"], run["t"]), run["a1"], w["a0"])):
                if w["a0"] > run["a1"] + 0.05:
                    run["gaps"] = list(run.get("gaps") or []) + [(run["a1"], w["a0"])]
                run["gaps"] = list(run.get("gaps") or []) + list(w.get("gaps") or [])
                run["a1"] = max(run["a1"], w["a1"])
            else:
                if run:
                    out.append(run)
                run = dict(w, gaps=list(w.get("gaps") or []))
        if run:
            out.append(run)
    # ends on to the centreline of the wall each meets (a T or an L), never past it; an end stopped short by a door
    # beside that wall (Set E A101: door 107 at the exterior wall) runs on across the door, the door its opening
    for w in out:
        for end in ("a0", "a1"):
            at = w[end]
            best, met = None, False
            for o in out:
                # the wall met, or one whose own end stops short of this line at the corner (Office AE-100: the
                # corridor wall's faces start 1.8 ft short of the 200.03 west wall, door D03 at that corner)
                if o is w or o["axis"] == w["axis"] or not (o["a0"] - CORNER_SHORT_FT <= w["c"] <= o["a1"] + CORNER_SHORT_FT):
                    continue
                d = (at - o["c"]) if end == "a0" else (o["c"] - at)      # how far the centreline lies beyond this end
                if 0 < d <= min(o["t"], JUNCTION_BAND_FT) / 2 + END_DOOR_FT and (best is None or d < best[0]):
                    best = (d, o)
                # an end already past a wall's centreline, inside its faces, is at the wall it meets: it never runs
                # on to the next wall beyond (Set E A101: 111-E ended inside the 100-N wall and ran on 4.5 ft to a
                # short piece past it once 100-N was read at its own 5.4 pt, not merged with the counter beside it)
                met = met or -min(o["t"], JUNCTION_BAND_FT) / 2 <= d <= 0
            if not met:
                # an existing wall the end butts, across a door hung against it (Lansing A101: the classroom entry walls
                # stopped at the door jamb, 3.5 ft short of the grey toilet wall the frame is set against); never past the
                # first existing wall it already reaches (the demising wall at its exterior pier, the shell beyond)
                butt = []
                for o in existing or []:
                    if o["axis"] == w["axis"] or not o["a0"] <= w["c"] <= o["a1"]:
                        continue
                    d = (at - o["c"] - o["t"] / 2) if end == "a0" else (o["c"] - o["t"] / 2 - at)
                    butt.append((d, o))
                butt.sort(key=lambda b: b[0])
                for d, o in butt:
                    if d <= -o["t"] - BUTT_FT:
                        continue                      # passed (or the end lies beyond it)
                    if BUTT_FT < d <= END_DOOR_FT and (best is None or d < best[0] - min(best[1]["t"], JUNCTION_BAND_FT) / 2):
                        best = (d, dict(o, t=0.0, c=o["c"] + (o["t"] / 2 if end == "a0" else -o["t"] / 2)))
                    break
            if best is None or met:
                continue
            d, o = best
            face = min(o["t"], JUNCTION_BAND_FT) / 2
            if d > face + 0.35:
                gap = (o["c"] + face, at) if end == "a0" else (at, o["c"] - face)
                # no slack past the gap: there it runs into the met wall, whose hatch reads as a swing's chords
                # (Jefferson Barracks A-401: vest-E's free end ran 4 ft on to the hatched infill once that wall was
                # read at its own faces)
                if evidence is not None and not evidence(w["axis"], w["c"], w["t"], gap[0], gap[1], slack=0.0):
                    continue                      # no door or window drawn there: the wall ends where it is drawn
                w["gaps"] = list(w.get("gaps") or []) + [gap]
            w[end] = o["c"]
    return out


STEP_FT = 0.12                   # pieces this much (and STEP_SHARE) apart in thickness, each STEP_RUN_FT or longer,
STEP_SHARE = 0.2                 # are two walls where a wall tees in between them
STEP_RUN_FT = 3.0
CORNER_SHORT_FT = 2.0            # a wall met at a corner may stop this short of the meeting wall's line
JUNCTION_BAND_FT = 1.2           # a crossing wall fills at most this much of a break (its read thickness can be inflated)
BUTT_FT = 0.05                   # an end this close to an existing wall's face (or inside it) already butts it
END_DOOR_FT = 4.5                # an end carried across a door to the wall beyond: a single door's width at most


def _crossed(walls, axis, c, lo, hi) -> bool:
    """a wall crossing this line fills most of lo..hi: a junction, not an opening"""
    filled = 0.0
    for o in walls:
        if o["axis"] == axis or not (o["a0"] - 0.5 <= c <= o["a1"] + 0.5):
            continue
        half = min(o["t"], JUNCTION_BAND_FT) / 2
        filled += max(0.0, min(hi, o["c"] + half) - max(lo, o["c"] - half))
    return filled >= 0.5 * (hi - lo)


GLAZING_SHARE = 0.7              # a break in a wall's heavy faces this much drawn in a lighter pen is glass
HEAVY_PT = 0.9                   # a wall drawn in no pen this heavy has no heavy faces to break


def _union(ivs: list) -> list:
    out = []
    for lo, hi in sorted(ivs):
        if out and lo <= out[-1][1] + 0.05:
            out[-1][1] = max(out[-1][1], hi)
        else:
            out.append([lo, hi])
    return out


GLAZING_LINE_FT = 3.0            # ...and at least this far along it past each end (Jefferson Barracks A-401)


SIDELIGHT_FT = 4.5              # ...a stretch freed only by setting such glass aside is a sidelight this wide at most
FACE_OFF = 0.25                 # a wall face lies at least this share of the thickness off the centreline


def glazing_gaps(walls: list[dict], page: dict | None, fx: float, fy: float) -> int:
    """A window or storefront drawn in the wall line: the wall's heavy faces stop and the glass and frame run on in a
    lighter pen (Set E A101: W4 in Hallway 101's north wall, glazing in the 0.48 pt pen between 1.2 pt wall faces).
    That stretch is a break in the wall (openings_of then tells it from a junction). -> breaks added"""
    if not page:
        return 0
    W, H = page["W"], page["H"]
    sx, sy = W / fx, H / fy
    by_axis = {"h": [], "v": []}
    for x0, y0, x1, y1, pen in page["segs"]:
        wpt = page["pens"][pen]["width_pt"]
        if abs(y1 - y0) <= 0.5 and abs(x1 - x0) > 0.5:
            by_axis["h"].append(((y0 + y1) / 2 / sy, min(x0, x1) / sx, max(x0, x1) / sx, wpt))
        elif abs(x1 - x0) <= 0.5 and abs(y1 - y0) > 0.5:
            by_axis["v"].append(((x0 + x1) / 2 / sx, min(y0, y1) / sy, max(y0, y1) / sy, wpt))
    added = 0
    for w in walls:
        if w.get("axis") not in by_axis:
            continue
        # the whole wall line: a wall that is mostly window (Set E A101's Hallway 101 north wall, W4 and a door in
        # 13 ft) has its heavy faces on the walls it continues
        lo_, hi_ = w["a0"], w["a1"]
        grew = True
        while grew:                      # the collinear walls it continues, end to end
            grew = False
            for o in walls:
                if o is not w and o.get("axis") == w["axis"] and abs(o["c"] - w["c"]) <= 0.3 and \
                        o["a1"] >= lo_ - 1.0 and o["a0"] <= hi_ + 1.0 and (o["a0"] < lo_ or o["a1"] > hi_):
                    lo_, hi_, grew = min(lo_, o["a0"]), max(hi_, o["a1"]), True
        lo_, hi_ = min(lo_, w["a0"] - GLAZING_LINE_FT), max(hi_, w["a1"] + GLAZING_LINE_FT)
        mine = [(a0, a1, wpt) for c, a0, a1, wpt in by_axis[w["axis"]]
                if abs(c - w["c"]) <= w["t"] / 2 + 0.1 and a1 > lo_ and a0 < hi_]
        if not mine:
            continue
        top = max(wpt for _a, _b, wpt in mine)
        if top < HEAVY_PT:
            continue
        # a face lies off the wall's centreline: heavy glass drawn down the middle of a sidelight (Highline A3.01's
        # door pairs, two 1.2 pt strokes on the centreline between the frames) is no face
        faced = [(a0, a1, wpt) for c, a0, a1, wpt in by_axis[w["axis"]]
                 if FACE_OFF * w["t"] <= abs(c - w["c"]) <= w["t"] / 2 + 0.1 and a1 > lo_ and a0 < hi_]
        heavy = _union([[a, b] for a, b, wpt in mine if wpt >= 0.8 * top])
        span = hi_ - lo_
        # heavy only in short pieces (ticks, a tag's mark): its faces are the light lines - unless the heavy faces
        # stand at both ends of a short wall that is mostly door and sidelight (Lansing A101's classroom entries)
        sparse = sum(min(b, hi_) - max(a, lo_) for a, b in heavy if b > lo_ and a < hi_) < 0.3 * span
        heavy = [[max(a, w["a0"]), min(b, w["a1"])] for a, b in heavy if b > w["a0"] and a < w["a1"]]
        on_faces = _union([[max(a, w["a0"]), min(b, w["a1"])] for a, b, wpt in faced
                           if wpt >= 0.8 * top and b > w["a0"] and a < w["a1"]])
        # a dashed line along the wall (a hidden or centre line through a CMU wall and its doors: Jefferson Barracks
        # A-401) is no glass
        thin = sorted((round(c, 2), a, b) for c, a, b, wpt in by_axis[w["axis"]]
                      if abs(c - w["c"]) <= w["t"] / 2 + 0.1 and b > w["a0"] and a < w["a1"] and wpt < 0.8 * top)
        dashed = _dash_pieces(thin)
        light = _union([[a, b] for c, a, b in thin if (c, a, b) not in dashed])
        def stretches(cover):
            out_, at_ = [], w["a0"]
            for lo, hi in cover:
                if lo > at_:
                    out_.append((at_, min(lo, w["a1"])))
                at_ = max(at_, hi)
            if at_ < w["a1"]:
                out_.append((at_, w["a1"]))
            return out_
        free = stretches(heavy)
        # ...and a sidelight's width where only the heavy glass down the middle runs on (a whole plumbing wall's
        # fixtures near its middle are no sidelight: Worcester A-101's 116/117 wet wall)
        free += [(lo, hi) for lo, hi in stretches(on_faces) if hi - lo <= SIDELIGHT_FT
                 and not any(min(hi, b) - max(lo, a) > 0 for a, b in free)]
        bracket = _union([[a, b] for a, b, wpt in faced if wpt >= 0.8 * top])     # the faces, past the run's ends too
        have = list(w.get("gaps") or [])
        for lo, hi in free:
            if hi - lo < OPENING_MIN_FT:
                continue
            if sparse and not (any(b <= lo + 0.05 for a, b in bracket) and any(a >= hi - 0.05 for a, b in bracket)):
                continue
            # the part not already a break the faces showed: a sidelight beside a door whose break stops where the
            # glazing frame's light lines run on along the face lines
            parts = [(lo, hi)]
            for a, b in sorted(have):
                parts = [q for p0, p1 in parts for q in ((p0, min(p1, a)), (max(p0, b), p1)) if q[1] - q[0] > 0.01]
            for p0, p1 in parts:
                if p1 - p0 < OPENING_MIN_FT:
                    continue
                glass = sum(max(0.0, min(p1, b) - max(p0, a)) for a, b in light)
                if glass < GLAZING_SHARE * (p1 - p0):
                    continue
                have.append((p0, p1))
                added += 1
        w["gaps"] = have
    return added


def openings_of(walls: list[dict]) -> None:
    """w["openings_ft"]: each break in a wall's faces the run was bridged across (FACE_DOOR_FT) that no wall crossing
    it fills: a door or a window (owner 2026-10-21: "subtract door and window openings"). A break where another wall
    tees in is that wall's junction, framed, not an opening."""
    for w in walls:
        ops, at = [], []
        for lo, hi in w.get("gaps") or []:
            if hi - lo < OPENING_MIN_FT or not (w["a0"] - 0.1 <= lo and hi <= w["a1"] + 0.1):
                continue
            filled = 0.0
            for o in walls:
                if o is w or o["axis"] == w["axis"]:
                    continue
                if not (o["a0"] - 0.5 <= w["c"] <= o["a1"] + 0.5):
                    continue                      # it does not reach this wall's line
                half = min(o["t"], JUNCTION_BAND_FT) / 2
                b0, b1 = o["c"] - half, o["c"] + half
                filled += max(0.0, min(hi, b1) - max(lo, b0))
            if filled < 0.5 * (hi - lo):
                ops.append(round(hi - lo, 2))
                at.append((lo, hi))
        w["openings_ft"] = ops
        w["openings_at"] = at


CROSS_MARGIN_FT = 0.25          # a face runs on this far past both faces of the wall it crosses
CROSS_FACE_TOL_FT = 0.04        # a stroke this close to a wall's face line is that face
CROSS_MIN = 2                   # a pair of lines running straight through this many walls ...
CAP_FT = 0.5                    # ...and ending at no wall (nothing across it within this): a grid or section line


def drop_crossing_lines(walls: list[dict], strokes: dict) -> list[dict]:
    """Walls join (an L, a T) and end at walls: CAD trims a wall's faces where another wall meets it. A pair of parallel
    lines whose two strokes both pass unbroken through CROSS_MIN or more walls, and run out at an end where no wall stops
    them, is a grid line or a section line drawn double, never a wall; every candidate drawn on those two strokes goes.
    Live 2026-10-19, Bank A-1.1: grid line 4 is two lines 13" apart running from its bubble out past the east wall,
    through both exterior walls and the stair, to past the west wall; framing read it as SS-358 across the hall and the
    stair."""
    import bisect
    cs = {ax: [l[0] for l in strokes.get(ax) or []] for ax in ("h", "v")}

    def face_stroke(axis, c, a0, a1):
        """The stroke drawn on this face line along most of a0..a1, or None."""
        lines, cc = strokes.get(axis) or [], cs.get(axis) or []
        best, k = None, bisect.bisect_left(cc, c - CROSS_FACE_TOL_FT)
        while k < len(lines) and lines[k][0] <= c + CROSS_FACE_TOL_FT:
            ov = min(a1, lines[k][2]) - max(a0, lines[k][1])
            if ov > 0 and (best is None or ov > best[0]):
                best = (ov, lines[k])
            k += 1
        return best[1] if best else None

    def across(p, w, slack):
        """p reaches across w's line."""
        return p["a0"] - slack <= w["c"] - w["t"] / 2 and p["a1"] + slack >= w["c"] + w["t"] / 2

    perp = {ax: [p for p in walls if p["axis"] != ax] for ax in ("h", "v")}
    out = []
    for w in walls:
        f1 = face_stroke(w["axis"], w["c"] - w["t"] / 2, w["a0"], w["a1"])
        f2 = face_stroke(w["axis"], w["c"] + w["t"] / 2, w["a0"], w["a1"])
        if f1 is None or f2 is None:
            out.append(w)
            continue
        lo, hi = max(f1[1], f2[1]), min(f1[2], f2[2])
        through = {round(p["c"]) for p in perp[w["axis"]] if across(p, w, 0.0)
                   and lo < p["c"] - p["t"] / 2 - CROSS_MARGIN_FT and hi > p["c"] + p["t"] / 2 + CROSS_MARGIN_FT}
        free = [not any(abs(p["c"] - e) <= p["t"] / 2 + CAP_FT and across(p, w, CAP_FT) for p in perp[w["axis"]])
                for e in (lo, hi)]
        if len(through) >= CROSS_MIN and any(free):
            continue
        out.append(w)
    return out


def _intervals_minus(lo, hi, taken):
    out, cur = [], lo
    for a, b in sorted(taken):
        if b <= cur or a >= hi:
            continue
        if a > cur:
            out.append((cur, a))
        cur = max(cur, b)
    if cur < hi:
        out.append((cur, hi))
    return out


SPREAD_FT = (0.25, 1.6)         # a merged wall line whose own faces lie this far apart is a wall by itself


def merged_walls(lines, axis: str, f_across: float, f_along: float) -> tuple[list[dict], list]:
    """(walls, the lines left over). wall_lines merges the two faces of a partition (3-5/8" stud + board is 0.41 ft, inside
    its merge tolerance) into one line that keeps both faces: their spread is the wall's thickness. Live 2026-10-19,
    Bank A-1.1: 4" spreads carry 1,300 of the plan's LF, the 8" and 14" CMU and exterior walls most of the rest."""
    walls, rest = [], []
    for m in lines:
        cs = [f.c for f in (m.faces or [])] or [m.c]
        spread = (max(cs) - min(cs)) * f_across
        if SPREAD_FT[0] <= spread <= SPREAD_FT[1] and (m.hi - m.lo) * f_along >= MIN_RUN_FT:
            walls.append({"axis": axis, "c": (max(cs) + min(cs)) / 2 * f_across, "a0": m.lo * f_along, "a1": m.hi * f_along,
                          "t": spread})
        else:
            rest.append(m)
    return walls, rest


def pair_walls(lines, axis: str, f_across: float, f_along: float) -> list[dict]:
    """Walls from one orientation's face lines (c, lo, hi in page fractions): each face pairs with the nearest parallel
    face PAIR_FT away along their overlap; a face stretch already paired on that side is not paired again on it. A face
    pairs once on each side: two walls drawn against each other share the line between them (Cherry Hill A2.1: the
    existing shell's inner face is its new furring's outer face; one pairing per line left the furring unread). The
    thin-line reader keeps one pairing per line: there a second side reads chases and casework (Set E A101)."""
    faces = sorted(((m.c * f_across, m.lo * f_along, m.hi * f_along) for m in lines), key=lambda x: x[0])
    above, below = [[] for _ in faces], [[] for _ in faces]
    walls = []
    for i, (ci, li, hi_) in enumerate(faces):
        cands = [(cj - ci, j) for j, (cj, _, _) in enumerate(faces) if j != i and PAIR_FT[0] <= cj - ci <= PAIR_FT[1]]
        for gap, j in sorted(cands):
            cj, lj, hj = faces[j]
            lo, hi = max(li, lj), min(hi_, hj)
            if hi - lo < OVERLAP_MIN_FT:
                continue
            for a, b in _intervals_minus(lo, hi, above[i] + below[j]):
                if b - a >= MIN_RUN_FT:
                    walls.append({"axis": axis, "c": (ci + cj) / 2, "a0": a, "a1": b, "t": gap})
                    above[i].append((a, b))
                    below[j].append((a, b))
    return walls


FIXTURE_T = 2.5                 # a piece this many times a wall's thickness beside it, set FIXTURE_INSET_FT in
FIXTURE_INSET_FT = 0.5          # from both its ends, is a counter or a sink
ASSEMBLY_GAP_FT = 0.6           # parallel walls whose faces are this close are one assembly (stud + CMU + stud, veneer + studs)


LABEL_BOX_FT = 4.0              # a "wall" this short around a text line is the box of a tag
END_REACH_FT = 4.0             # a thin double-line wall meets another wall within this at both ends (a door's width)
FURNITURE_FT = 5.0             # a thin double-line piece shorter than this must meet a wall LONG_WALL_FT or longer
LONG_WALL_FT = 8.0


TAG_END_FT = 0.5                # a leader this near a wall's end, on a wall it lands along, is that wall's
JAMB_FT = 2.5                   # a piece this short beside a wall four times its length is a jamb or corner box
DOOR_MIN_FT = 2.0               # the narrowest door opening
DOOR_RUN_FT = 12.0              # a wall piece facing another of its line across this is broken by a door, not free:
                                # an overhead door's 10 ft (Yorktown A-1's D8). Pieces are joined only across
                                # FACE_DOOR_FT; this only keeps them
END_CAP_FT = 0.1                # a stroke leaving a wall's face this near its end returns it (turns a corner)
RETURN_FT = 3.0                 # ...when no longer than this (a long line there is a crossing wall or a dimension)
END_STROKE_FT = 0.6             # a wall's end this close to a long drawn line across it butts that line
SIBLING_FT = 40.0               # a free-ended thin wall with a framed twin this near (same span, same thickness) is
                                # one of a row of like rooms' partitions: Office AE-100's offices, their north ends on
                                # an existing wall drawn as grey fill, no line to butt


def drop_tag_boxes(walls: list[dict], text_at: list) -> list[dict]:
    """Walls minus tag boxes: a short pair around a text line ("SS-358" in its rectangle). Run before the assemblies are
    merged too (Challis A101: the W6BB tag box set 9 pt off the vestibule wall merged in as a layer, moving its centre)."""
    from shapely.geometry import Point, box
    keep = []
    for w in walls:
        if w["a1"] - w["a0"] < LABEL_BOX_FT:
            lo, hi = w["c"] - w["t"] / 2 - 0.05, w["c"] + w["t"] / 2 + 0.05
            rect = box(w["a0"], lo, w["a1"], hi) if w["axis"] == "h" else box(lo, w["a0"], hi, w["a1"])
            if any(rect.contains(Point(p)) for p in text_at):
                continue
        keep.append(w)
    return keep


def drop_false_walls(walls: list[dict], text_at: list, strokes: dict | None = None) -> list[dict]:
    """Walls minus tag boxes (a short pair around a text line: "SS-358" in its rectangle) and minus thin double lines that
    run free at an end (a grid line or a match line drawn double, out past the building to its bubble). With
    ``strokes`` (page_lines), an end on a long line drawn across it is not free: a partition butting an existing wall
    the readers did not frame (Office AE-100's 200.14/200.13 wall at the existing north wall)"""
    long_across = {ax: [l for l in (strokes or {}).get(ax, []) if l[2] - l[1] >= LONG_WALL_FT] for ax in ("h", "v")}
    from shapely.geometry import LineString, Point
    from shapely.strtree import STRtree
    keep = drop_tag_boxes(walls, text_at)
    geoms = [LineString(_seg(w)) for w in keep]
    tree = STRtree(geoms) if geoms else None

    def across_door(i, w, end, cross=False):
        """the same wall line (same line, same thickness) carries on past a door's width from this end: a wall broken
        by its doors (Office AE-100's corridor wall: nine barn doors, pieces 1.5 to 6 ft between them)"""
        at = w[end]
        for j, o in enumerate(keep):
            if j == i or o["axis"] != w["axis"] or abs(o["c"] - w["c"]) > 0.1 or abs(o["t"] - w["t"]) > 0.12:
                continue
            gap = (o["a0"] - at) if end == "a1" else (at - o["a1"])
            if 0.0 <= gap <= DOOR_RUN_FT:
                return True
        # ...or, for a piece whose other end is held (``cross``), a door's width on, a wall line drawn across it: a
        # wall's last door, out to the existing wall it meets (Yorktown A-1's P6 east wall: D7, then the existing south
        # wall 4.6 ft on; Office AE-100's C2 wall: a corner, then D16.2 to the mechanical room's wall)
        if not cross:
            return False
        sign = 1 if end == "a1" else -1
        reach = w["t"] / 2 + 0.3                 # the line across may stop at this wall's face (Office' corridor wall)
        return any(DOOR_MIN_FT <= sign * (l[0] - at) <= DOOR_RUN_FT and l[1] <= w["c"] + reach and l[2] >= w["c"] - reach
                   for l in long_across["v" if w["axis"] == "h" else "h"])

    out = []
    for i, w in enumerate(keep):
        # broken by doors at both ends, the last of them out to a wall line across (Office AE-100's 200.03 west wall:
        # 4.8 ft between D03, onto the corridor wall, and D02)
        a0, a1 = across_door(i, w, "a0"), across_door(i, w, "a1")
        door_run = w.get("double") and (a0 or across_door(i, w, "a0", a1)) and (a1 or across_door(i, w, "a1", a0))
        if w.get("double") and w["a1"] - w["a0"] < FURNITURE_FT and not door_run:
            # a short thin pair is a wall only where it meets a long wall (a closet, a jamb return); a desk, a chair or a
            # counter drawn in double lines joins only other short pieces (live 2026-10-19, Bank A-1.0's furniture)
            ends = [Point(e).buffer(0.8) for e in _seg(w)]
            if not any(j != i and keep[j]["a1"] - keep[j]["a0"] >= LONG_WALL_FT and geoms[j].intersects(e)
                       for e in ends for j in tree.query(e)):
                continue
        if w.get("double"):
            def free_end(e, end, cross=False):
                if across_door(i, w, end, cross):
                    return False                 # a door opening, not a free end
                if _on(long_across["v" if w["axis"] == "h" else "h"], w[end], w["c"], END_STROKE_FT):
                    return False                 # butts a drawn wall line
                f0, f1 = w["c"] - w["t"] / 2, w["c"] + w["t"] / 2

                def returns(l):
                    """a short stroke leaving a face outward at the end: the wall turns a corner. A cap across both faces
                    does not count: it closes a box (a door leaf, a table's row) as often as a wall"""
                    return abs(l[0] - w[end]) <= w["t"] + END_CAP_FT and l[2] - l[1] <= RETURN_FT and \
                        (abs(l[2] - f0) <= END_CAP_FT or abs(l[1] - f1) <= END_CAP_FT)
                if any(returns(l) for l in (strokes or {}).get("every", {}).get("v" if w["axis"] == "h" else "h", ())):
                    return False                 # turns into a return too short to read as a wall (Jefferson Barracks
                                                 # A-401's lavatory walls, 0.8 ft back to the existing wall)
                ex, ey = (w[end], w["c"]) if w["axis"] == "h" else (w["c"], w[end])
                if any(_seg_dist((ex, ey), (a, b), (c, d)) <= END_STROKE_FT + w["t"] / 2
                       for a, b, c, d in (strokes or {}).get("slant", ())):
                    return False                 # butts a skewed wall (Yorktown A-1's P13 leg)
                pt = Point(e).buffer(END_REACH_FT)
                return not any(j != i and geoms[j].intersects(pt) and keep[j]["axis"] != w["axis"] or
                               (j != i and keep[j]["axis"] == w["axis"] and geoms[j].distance(Point(e)) <= END_REACH_FT
                                and abs(keep[j]["c"] - w["c"]) > 0.3)
                               for j in tree.query(pt))
            loose = [free_end(e, end) for e, end in zip(_seg(w), ("a0", "a1"))]
            # one end held, the other a door's width short of a wall line across: the wall's last door
            free = all(loose) or any(loose) and free_end(*[(e, end) for e, end, f in zip(_seg(w), ("a0", "a1"), loose)
                                                           if f][0], cross=True)
            if free and not any(o.get("double") is False and o["axis"] == w["axis"] and abs(o["t"] - w["t"]) <= 0.12
                                and abs(o["a0"] - w["a0"]) <= 0.3 and abs(o["a1"] - w["a1"]) <= 0.3
                                and 0.5 < abs(o["c"] - w["c"]) <= SIBLING_FT for o in keep):
                continue
        out.append(w)
    return out


# A plan that fills its walls (a grey or black poche between the faces) draws every wall that way; two thin lines with no
# fill between them there are casework, a counter, a raised platform or a furniture outline (live 2026-10-22, a bank plan's A-100:
# the lobby seating feature's outline, 50.7 LF in 6 runs, and the lounge counter, 11.7 LF, framed as interior walls).
FILLED_PLAN_SHARE = 0.6          # this share of the candidates' LF runs inside filled shapes: a plan that fills its walls
UNFILLED_MAX = 0.15              # ...where a candidate with less than this share of its centreline in a fill is not a wall
FILL_REACH_FT = 0.25             # a centreline this close to a fill runs in it (merged and re-centred walls sit off the band)
FILL_MIN_SF = 0.5                # fills smaller than this are tag boxes, arrows and dots, not wall poche


_FILLS: dict = {}
_FILLS_LOCK = __import__("threading").Lock()


def fill_area(source_dir, sheet_id: str, ft_per_pt: float):
    """_fill_area, kept per file version, page and scale: every framing ask on a sheet parsed its drawings again
    (live 2026-10-29, Set E demo A101: 2.2 s a call). Shapely geometries are immutable, so callers share one."""
    import sheet_image
    fname, page_no = sheet_image._parse_key(sheet_id)
    try:
        st = (Path(source_dir) / Path(fname).name).stat()
    except OSError:
        return _fill_area(source_dir, sheet_id, ft_per_pt)
    key = (str(Path(source_dir) / Path(fname).name), st.st_mtime_ns, st.st_size, page_no, round(ft_per_pt, 12))
    with _FILLS_LOCK:
        if key in _FILLS:
            return _FILLS[key]
    got = _fill_area(source_dir, sheet_id, ft_per_pt)
    with _FILLS_LOCK:
        _FILLS[key] = got
        while len(_FILLS) > 6:
            _FILLS.pop(next(iter(_FILLS)))
    return got


def _fill_area(source_dir, sheet_id: str, ft_per_pt: float):
    """The union of the sheet's non-white filled shapes in feet (the page's visual frame), or None."""
    import pdfdoc
    import sheet_image
    from shapely.geometry import Polygon
    from shapely.ops import unary_union
    fname, page_no = sheet_image._parse_key(sheet_id)
    try:
        doc = pdfdoc.open_pdf(Path(source_dir) / Path(fname).name)
    except Exception:   # noqa: BLE001 - no fills read: nothing is dropped
        return None
    try:
        page = doc[page_no]
        m = page.rotation_matrix if page.rotation else None
        polys = []
        for dr in pdfdoc.shared_drawings(page):
            fill = dr.get("fill")
            if not fill or min(fill) >= 0.95:
                continue
            pts = []
            for it in dr["items"]:
                if it[0] == "l":
                    pts += [it[1], it[2]]
                elif it[0] == "re":
                    r = it[1]
                    pts += [pdfdoc.Point(r.x0, r.y0), pdfdoc.Point(r.x1, r.y0), pdfdoc.Point(r.x1, r.y1), pdfdoc.Point(r.x0, r.y1)]
                elif it[0] == "qu":
                    q = it[1]
                    pts += [q.ul, q.ur, q.lr, q.ll]
                elif it[0] == "c":
                    pts += [it[1], it[4]]
            if len(pts) < 3:
                continue
            if m is not None:
                pts = [p * m for p in pts]
            poly = Polygon([(p.x * ft_per_pt, p.y * ft_per_pt) for p in pts]).buffer(0)
            if poly.area >= FILL_MIN_SF:
                polys.append(poly)
    finally:
        doc.close()
    return unary_union(polys) if polys else None


def inside_fill(w: dict, fills) -> float:
    """Share of a wall's length along which its band (both faces, FILL_REACH_FT out) overlaps the sheet's filled shapes: a
    merged or re-centred wall sits off its poche, so the band is read, not the centreline."""
    from shapely.geometry import box
    if fills is None or w["a1"] <= w["a0"]:
        return 0.0
    half = w["t"] / 2 + FILL_REACH_FT
    band = box(w["a0"], w["c"] - half, w["a1"], w["c"] + half) if w["axis"] == "h" else \
        box(w["c"] - half, w["a0"], w["c"] + half, w["a1"])
    hit = band.intersection(fills)
    if hit.is_empty:
        return 0.0
    k = 0 if w["axis"] == "h" else 1
    spans = sorted((g.bounds[k], g.bounds[k + 2]) for g in getattr(hit, "geoms", [hit]) if not g.is_empty)
    covered, at = 0.0, w["a0"]
    for lo, hi in spans:
        lo, hi = max(lo, at), min(hi, w["a1"])
        if hi > lo:
            covered += hi - lo
            at = hi
    return covered / (w["a1"] - w["a0"])


def drop_unfilled(walls: list[dict], fills) -> tuple[list[dict], list[dict]]:
    """(kept, dropped): on a plan that fills its walls, the candidates drawn with no fill are not walls."""
    if fills is None or not walls:
        return walls, []
    share = [inside_fill(w, fills) for w in walls]
    total = sum(w["a1"] - w["a0"] for w in walls)
    filled = sum(w["a1"] - w["a0"] for w, s in zip(walls, share) if s >= 0.5)
    if not total or filled < FILLED_PLAN_SHARE * total:
        return walls, []
    return ([w for w, s in zip(walls, share) if s >= UNFILLED_MAX],
            [w for w, s in zip(walls, share) if s < UNFILLED_MAX])


EXISTING_LUM = (170, 240)        # a light grey poche: the existing walls a renovation plan keeps (new walls drawn black)
EXISTING_COVER = 0.8
# An existing wall drawn as an unfilled grey outline with a new wall laid against it, the new wall's back face also the
# existing wall's face: the pair of the grey face and that shared face is the existing wall, never a layer of the new one
# (Milwaukee A102: existing walls #7f7f7f, the new S3B furring 1.56 pt black on the existing north wall; the grey north
# face + the furring's back face read as an 18 pt wall and merge_assemblies fused the furring into it, a 29 pt wall whose
# centreline missed the furring: both Men/Women furrings, 22 LF, went unreported). Only a pair whose other face is a
# wall of its own's face: Yorktown A1, Office AE-100 and Set E A101 draw new walls and hatch beside grey lines.
EXISTING_PEN_GREY = (0x60, 0xD0)  # a stroke whose r = g = b lies in this range is a grey pen (black is 0, white masks 0xff)
EXISTING_FACE_FT = 0.05           # a stroke this close to a wall's face line, parallel, is that face
MIXED_OTHER = 0.2                 # ...the other face in no grey pen: grey along at most this share of it


def _grey_pen_strokes(source_dir, sheet_id: str, fx: float, fy: float) -> dict:
    """{"h": [(c, lo, hi)], "v": [...]} in feet: the sheet's axis-aligned strokes drawn in a neutral grey pen"""
    import linear_networks as ln
    from canvas_export import _parse_key
    out = {"h": [], "v": []}
    try:
        name, page_no = _parse_key(sheet_id)
        page = _framed(ln.read_page(Path(source_dir) / Path(name).name, page_no))
    except (OSError, IndexError, ValueError):
        return out
    sx, sy = page["W"] / fx, page["H"] / fy
    grey = set()
    for k, p in enumerate(page["pens"]):
        col = str(p.get("colour") or "")
        if len(col) == 7 and col[1:3] == col[3:5] == col[5:7] and EXISTING_PEN_GREY[0] <= int(col[1:3], 16) <= EXISTING_PEN_GREY[1]:
            grey.add(k)
    for x0, y0, x1, y1, pen in page["segs"]:
        if pen not in grey:
            continue
        if abs(y1 - y0) <= 0.5:
            out["h"].append(((y0 + y1) / 2 / sy, min(x0, x1) / sx, max(x0, x1) / sx))
        elif abs(x1 - x0) <= 0.5:
            out["v"].append(((x0 + x1) / 2 / sx, min(y0, y1) / sy, max(y0, y1) / sy))
    return out


def _grey_shares(w: dict, grey: dict) -> tuple[float, float]:
    """the share of the wall's (low, high) face lines drawn in a grey pen"""
    n = w["a1"] - w["a0"]
    if n <= 0:
        return 0.0, 0.0
    shares = []
    for f in (w["c"] - w["t"] / 2, w["c"] + w["t"] / 2):
        on = _union([(max(lo, w["a0"]), min(hi, w["a1"])) for c, lo, hi in grey.get(w["axis"]) or []
                     if abs(c - f) <= EXISTING_FACE_FT and hi > w["a0"] and lo < w["a1"]])
        shares.append(sum(b - a for a, b in on) / n)
    return shares[0], shares[1]


def _existing_behind(walls: list[dict], grey: dict) -> list[bool]:
    """Per wall: one face grey along EXISTING_COVER of it, the other in no grey pen and the near face of another wall
    (no grey face either) running along most of it beyond: an existing wall with a new wall laid against it"""
    shares = [_grey_shares(w, grey) for w in walls]
    out = []
    for w, (lo_g, hi_g) in zip(walls, shares):
        hit = False
        if max(lo_g, hi_g) >= EXISTING_COVER and min(lo_g, hi_g) <= MIXED_OTHER:
            s = 1 if hi_g <= MIXED_OTHER else -1           # the side of the shared (new) face
            f = w["c"] + s * w["t"] / 2
            hit = any(q is not w and q["axis"] == w["axis"] and max(sq) <= MIXED_OTHER
                      and abs(q["c"] - s * q["t"] / 2 - f) <= EXISTING_FACE_FT and s * (q["c"] - w["c"]) > 0
                      and min(q["a1"], w["a1"]) - max(q["a0"], w["a0"]) >= 0.5 * (w["a1"] - w["a0"])
                      for q, sq in zip(walls, shares))
        out.append(hit)
    return out


# Worcester A-101: the legend draws NEW WALL as a grey-filled swatch and EXISTING WALL as an empty outline, the reverse of
# Jefferson Barracks; the existing walls kept were framed as new (82 LF in scope, gross +24%).
NEW_WALL_LABEL = re.compile(r"^\s*NEW\s+(?:WALLS?|PARTITIONS?)\s*$", re.I)
EXISTING_WALL_LABEL = re.compile(r"^\s*EXISTING\s+(?:WALLS?|PARTITIONS?)(?:\s+TO\s+REMAIN)?\s*$", re.I)
SWATCH_REACH_PT = 90.0          # a legend swatch is drawn this close beside its label
SWATCH_MIN_W = 2.0              # ...as a band at least this many label heights long (a glyph is not)
FILL_JOINT_FT = 0.1             # fill pieces of one wall this close are one new stretch


def _filled_drawings(source_dir, sheet_id: str):
    """(segments in page points, drawing of each, drawing -> bbox) of the sheet's non-white filled paths"""
    import numpy as np
    import sheet_image
    import glazing
    pv = sheet_image._page_vectors(Path(source_dir), sheet_id)
    if sheet_image.VIEW_ROTATION.get():          # a rotated drawing's square frame (_with_rotated_drawing)
        pv = sheet_image._rotated_view(pv, sheet_image.VIEW_ROTATION.get())
    W, H = pv["W"], pv["H"]
    fills = pv.get("drawing_fill") or {}

    def lum(rgb):
        return 255 * sum(c * w for c, w in zip(rgb, (.2126, .7152, .0722))) if rgb else 255
    dark = {k for k, f in fills.items() if f.get("fill_rgb") and lum(f["fill_rgb"]) < glazing.WHITE_LUM}
    s = np.asarray(pv["segs"], dtype=float).reshape(-1, 4) * np.array([W, H, W, H])
    drw = np.asarray(pv["seg_drawing"], dtype=int)
    m = np.isin(drw, list(dark)) if dark else np.zeros(len(drw), dtype=bool)
    return s, m, drw, W, H


def new_walls_filled(source_dir, sheet_id: str, plan_lines: list) -> bool:
    """The sheet's legend draws NEW WALL as a filled swatch and EXISTING WALL as an outline with no fill"""
    import numpy as np
    new = [ln for ln in plan_lines or [] if NEW_WALL_LABEL.match(ln.get("text") or "") and len(ln.get("bbox") or []) == 4]
    old = [ln for ln in plan_lines or [] if EXISTING_WALL_LABEL.match(ln.get("text") or "") and len(ln.get("bbox") or []) == 4]
    if not new or not old:
        return False
    try:
        s, filled, drw, W, H = _filled_drawings(source_dir, sheet_id)
    except (FileNotFoundError, IndexError, ValueError, OSError, KeyError):
        return False

    def swatch(ln):
        """'filled' / 'outline' / None: what is drawn beside the label, its text left out"""
        x0, y0, x1, y1 = ln["bbox"][0] * W, ln["bbox"][1] * H, ln["bbox"][2] * W, ln["bbox"][3] * H
        h = max(y1 - y0, 1.0)
        xs, ys = (s[:, 0] + s[:, 2]) / 2, (s[:, 1] + s[:, 3]) / 2
        near = (np.abs(ys - (y0 + y1) / 2) <= h) & (((xs < x0) & (xs >= x0 - SWATCH_REACH_PT)) |
                                                     ((xs > x1) & (xs <= x1 + SWATCH_REACH_PT)))
        if not near.any():
            return None
        for k in set(drw[near & filled].tolist()):
            mine = s[drw == k]
            if np.ptp(mine[:, [0, 2]]) >= SWATCH_MIN_W * h and np.ptp(mine[:, [1, 3]]) <= 1.5 * h:
                return "filled"
        return "outline"
    return any(swatch(ln) == "filled" for ln in new) and any(swatch(ln) == "outline" for ln in old)


def new_parts(walls: list[dict], source_dir, sheet_id: str, fx: float, fy: float) -> list[dict]:
    """Each wall cut to the stretches a fill runs along inside its band: on a sheet whose new walls are the filled ones,
    an unfilled stretch (an existing wall, the old wall a new infill sits in) is not new framing"""
    import numpy as np
    s, filled, drw, W, H = _filled_drawings(source_dir, sheet_id)
    s, drw = s[filled] * np.array([fx / W, fy / H, fx / W, fy / H]), drw[filled]
    out = []
    for w in walls:
        i, j, a, b = (0, 2, 1, 3) if w["axis"] == "v" else (1, 3, 0, 2)
        lo, hi = w["c"] - w["t"] / 2 - FACE_SLACK_FT, w["c"] + w["t"] / 2 + FACE_SLACK_FT
        m = (s[:, i] >= lo) & (s[:, i] <= hi) & (np.abs(s[:, i] - s[:, j]) < 0.02)
        ivs = []
        for k in set(drw[m].tolist()):
            e = s[m & (drw == k)]
            if np.ptp(e[:, i]) < WALL_FACES_FT[0]:
                continue                 # a fill's single edge in the band, or a sliver: not this wall's poche
            ivs += [(max(min(p, q), w["a0"]), min(max(p, q), w["a1"])) for p, q in zip(e[:, a], e[:, b])]
        ivs.sort()
        merged = []
        for p, q in ivs:
            if q <= p:
                continue
            if merged and p <= merged[-1][1] + FILL_JOINT_FT:
                merged[-1][1] = max(merged[-1][1], q)
            else:
                merged.append([p, q])
        out += [{**w, "a0": float(p), "a1": float(q)} for p, q in merged]
    return out


def drop_existing(walls: list[dict], source_dir, sheet_id: str, fx: float, fy: float) -> list[dict]:
    """Walls minus those drawn as a light grey fill between their faces: the existing building on a renovation plan
    (Jefferson Barracks A-401: its grey existing walls framed as new along their inner faces, 85 LF). Only while
    unfilled walls carry a good share of the plan, so a set that draws every new wall in grey keeps them (see new_parts
    for a legend that fills the new walls instead)."""
    import glazing
    import numpy as np
    try:
        s, fl, _w, lum = glazing.segments_lum(source_dir, sheet_id, (0.0, 0.0, 1.0, 1.0), fx, fy)
    except (FileNotFoundError, IndexError, ValueError, OSError):
        return walls
    grey = ((fl & 4) > 0) & (lum >= EXISTING_LUM[0]) & (lum < EXISTING_LUM[1])
    s = s[grey]

    def covered(w):
        """the share of the wall's two faces' length that grey fill edges run along inside its band: the poche between
        them, its edges on the faces or just inside them (Jefferson Barracks A-401's existing shower wall, drawn with
        tile lines 1.5" outside its grey core)"""
        i, j = (0, 2) if w["axis"] == "v" else (1, 3)
        lo, hi = w["c"] - w["t"] / 2 - 0.08, w["c"] + w["t"] / 2 + 0.08
        m = (s[:, i] >= lo) & (s[:, i] <= hi) & (np.abs(s[:, i] - s[:, j]) < 0.02)
        a, b = (s[m][:, 1], s[m][:, 3]) if w["axis"] == "v" else (s[m][:, 0], s[m][:, 2])
        run = np.clip(np.minimum(np.maximum(a, b), w["a1"]) - np.maximum(np.minimum(a, b), w["a0"]), 0, None)
        return min(1.0, float(run.sum()) / max(2 * (w["a1"] - w["a0"]), 0.1))
    grey_faces = _grey_pen_strokes(source_dir, sheet_id, fx, fy)
    existing = [covered(w) >= EXISTING_COVER or e for w, e in zip(walls, _existing_behind(walls, grey_faces))]
    total = sum(w["a1"] - w["a0"] for w in walls)
    kept = sum(w["a1"] - w["a0"] for w, e in zip(walls, existing) if not e)
    if total and kept < 0.3 * total:
        return walls
    return [w for w, e in zip(walls, existing) if not e]


# Cherry Hill A2.1: new 3-5/8" furring drawn in the plan's 0.96 pt wall pen against the existing shell, outlined on its
# own in a lighter 0.72 pt; the shared face is stroked once in each pen. The shell and its furring merged into one 24-41"
# assembly centred in the existing wall (58 LF of north furring framed 1 ft off its line, 66 LF missed, 78 LF false).
SHARED_FACE_FT = 0.05            # two walls whose facing faces lie this close share that face line
LINED_THICK = 1.5                # ...and one at least this many times the other's thickness, drawn in a lighter pen of the
LINED_COVER = 0.8                # same colour, is the wall the thin one lines: existing, when linings run this much of it


def drop_lined(walls: list[dict], source_dir, sheet_id: str, fx: float, fy: float) -> list[dict]:
    """Walls minus the existing walls a renovation lines with new furring: a wall drawn in one pen, a thinner wall in a
    heavier pen of the same colour sharing its face along LINED_COVER of it (new work drawn heavier than what stays).
    The lining is the new framing (its tag's leader runs across it into the existing wall); the wall it lines is not
    framed. Layers of one new build-up share a pen and stay; a grey or coloured line beside a wall is no lining (Set E
    A101's detail linework)."""
    import linear_networks as ln
    from canvas_export import _parse_key
    pairs = collections.defaultdict(list)          # thick wall -> the thinner walls sharing a face with it
    for k, o in enumerate(walls):
        for m, w in enumerate(walls):
            if m != k and w["axis"] == o["axis"] and o["t"] >= LINED_THICK * w["t"] and \
                    abs(abs(w["c"] - o["c"]) - (w["t"] + o["t"]) / 2) <= SHARED_FACE_FT and \
                    min(w["a1"], o["a1"]) > max(w["a0"], o["a0"]):
                pairs[k].append(m)
    if not pairs:
        return walls
    try:
        name, page_no = _parse_key(sheet_id)
        page = _framed(ln.read_page(Path(source_dir) / Path(name).name, page_no))
    except (OSError, IndexError, ValueError):
        return walls
    pen = {}

    def pen_of(k):
        if k not in pen:
            c = _face_pens(page, walls[k], fx, fy)
            pen[k] = c.most_common(1)[0][0] if c else None
        return pen[k]
    lined = set()
    for k, ms in pairs.items():
        o = walls[k]
        runs = [(max(walls[m]["a0"], o["a0"]), min(walls[m]["a1"], o["a1"])) for m in ms
                if pen_of(k) is not None and pen_of(m) is not None and pen_of(m)[1] == pen_of(k)[1]
                and pen_of(m)[0] > pen_of(k)[0]]
        if runs and sum(b - a for a, b in _union(runs)) >= LINED_COVER * (o["a1"] - o["a0"]):
            lined.add(k)
    return [w for k, w in enumerate(walls) if k not in lined]


def _line_pen_widths(page: dict, axis: str, c: float, lo: float, hi: float, fx: float, fy: float) -> set:
    """the widths (pt) of the strokes drawn along the line at ``c`` (to within SHARED_FACE_FT) between lo and hi, in feet"""
    sx, sy = page["W"] / fx, page["H"] / fy
    out = set()
    for x0, y0, x1, y1, pen in page["segs"]:
        if axis == "h" and abs(y1 - y0) <= 0.5:
            across, a0, a1 = (y0 + y1) / 2 / sy, min(x0, x1) / sx, max(x0, x1) / sx
        elif axis == "v" and abs(x1 - x0) <= 0.5:
            across, a0, a1 = (x0 + x1) / 2 / sx, min(y0, y1) / sy, max(y0, y1) / sy
        else:
            continue
        if abs(across - c) <= SHARED_FACE_FT and min(a1, hi) - max(a0, lo) > 0:
            out.add(page["pens"][pen]["width_pt"])
    return out


def drop_beside(walls: list[dict], source_dir, sheet_id: str, fx: float, fy: float) -> list[dict]:
    """Walls minus the thin double-line pieces (double_line_walls) that pair a heavy wall's face with a lighter line
    beside it: a piece with one line on or inside a wall read from heavy strokes (along most of it), the other out past
    that wall, drawn in a pen lighter than both of the wall's faces. That is the wall's face and a door frame or a
    leader, never a layer: merge_assemblies fused each into its wall (Milwaukee A102: 116-N's 1.56 pt south face and
    a 0.48 pt leader line 20 pt below, 117-W's faces and the 0.72 pt door frame beside it: 26.6 pt and 36 pt walls whose
    centrelines missed theirs). A layer of a build-up the heavy reader read only in part is drawn as heavy as the part
    (Set E A101: the C8B wall's 1.2 pt faces, its 0.24 pt layer lines read as the heavy pieces)."""
    import linear_networks as ln
    from canvas_export import _parse_key
    cand = []
    for k, d in enumerate(walls):
        if not d.get("double"):
            continue
        d0, d1 = d["c"] - d["t"] / 2, d["c"] + d["t"] / 2
        for h in walls:
            if h.get("double") or h["axis"] != d["axis"] or \
                    min(d["a1"], h["a1"]) - max(d["a0"], h["a0"]) < 0.5 * (d["a1"] - d["a0"]):
                continue
            h0, h1 = h["c"] - h["t"] / 2 - SHARED_FACE_FT, h["c"] + h["t"] / 2 + SHARED_FACE_FT
            if h0 <= d0 <= h1 and d1 > h1:
                cand.append((k, d1, h))
            elif h0 <= d1 <= h1 and d0 < h0:
                cand.append((k, d0, h))
    if not cand:
        return walls
    try:
        name, page_no = _parse_key(sheet_id)
        page = _framed(ln.read_page(Path(source_dir) / Path(name).name, page_no))
    except (OSError, IndexError, ValueError):
        return walls
    beside = set()
    for k, far, h in cand:
        d = walls[k]
        lo, hi = max(d["a0"], h["a0"]), min(d["a1"], h["a1"])
        faces = [_line_pen_widths(page, h["axis"], h["c"] + s * h["t"] / 2, lo, hi, fx, fy) for s in (-1, 1)]
        other = _line_pen_widths(page, d["axis"], far, lo, hi, fx, fy)
        if all(faces) and other and max(other) < min(max(f) for f in faces):
            beside.add(k)
    return [w for k, w in enumerate(walls) if k not in beside]


def merge_assemblies(walls: list[dict]) -> list[dict]:
    """One wall per assembly: a legend type is the whole build-up (Bank SS-6-BR: brick, air gap, insulation, 6"
    studs), and the plan draws its layers as parallel lines that read as two or three walls side by side, each counted."""
    out = []
    for axis in ("h", "v"):
        ws = sorted((dict(w) for w in walls if w["axis"] == axis), key=lambda w: w["c"])
        # a fixture against a wall, far thicker and stopping short of both its ends, is no wall and no layer (Jefferson
        # Barracks A-401: the trough sinks along the 116/117 lavatory walls, merged with them into one 2 ft wall)
        used = [any(q is not w and abs(q["c"] - w["c"]) - (q["t"] + w["t"]) / 2 <= ASSEMBLY_GAP_FT
                    and w["t"] > FIXTURE_T * q["t"] and w["a0"] - q["a0"] >= FIXTURE_INSET_FT
                    and q["a1"] - w["a1"] >= FIXTURE_INSET_FT for q in ws) for w in ws]
        fixtures = [w for w, u in zip(ws, used) if u]      # ...nor a second outline of it (the sink's rim)
        used = [u or any(abs(f["c"] - w["c"]) < (f["t"] + w["t"]) / 2 and min(f["a1"], w["a1"]) - max(f["a0"], w["a0"])
                         >= 0.8 * (w["a1"] - w["a0"]) for f in fixtures) for w, u in zip(ws, used)]
        for i, w in enumerate(ws):
            if used[i]:
                continue
            group = [w]
            used[i] = True
            changed = True
            while changed:
                changed = False
                for j, q in enumerate(ws):
                    if used[j]:
                        continue
                    for g in group:
                        face_gap = abs(q["c"] - g["c"]) - (q["t"] + g["t"]) / 2
                        ov = min(q["a1"], g["a1"]) - max(q["a0"], g["a0"])
                        # layers of one build-up run alongside for most of their length: a short jamb or corner
                        # piece beside a wall is not one of its layers (Office AE-100's C2 wall at the 200.17 corner)
                        lq, lg = q["a1"] - q["a0"], g["a1"] - g["a0"]
                        short_, long_ = (q, g) if lq < lg else (g, q)
                        stub = min(lq, lg) < JAMB_FT and max(lq, lg) >= 4 * min(lq, lg) and \
                            short_["t"] > 1.3 * long_["t"]          # a box thicker than the wall, not a layer
                        if face_gap <= ASSEMBLY_GAP_FT and ov >= 0.5 * min(lq, lg) and not stub:
                            group.append(q)
                            used[j] = changed = True
                            break
            lo = min(g["c"] - g["t"] / 2 for g in group)
            hi = max(g["c"] + g["t"] / 2 for g in group)
            out.append({"axis": axis, "c": (lo + hi) / 2, "t": hi - lo, "a0": min(g["a0"] for g in group),
                        "a1": max(g["a1"] for g in group), "layers": len(group), "double": all(g.get("double") for g in group),
                        "gaps": [d for g in group for d in g.get("door_gaps") or ()]})
    return out


def _end_points(w):
    if w["axis"] == "a":
        return [(w["p0"], w["p1"])]
    return [((w["a0"], w["c"]), (w["a1"], w["c"]))] if w["axis"] == "h" else [((w["c"], w["a0"]), (w["c"], w["a1"]))]


def _type_slanted(slanted: list[dict], tags: list[dict], walls: list[dict], default: dict | None,
                  tags_only: bool = False) -> None:
    """An angled wall takes the tag beside it (its leader's end, else the tag within reach), else the set's noted
    default, else the interior type the square walls carry most. ``tags_only``: the tags and the tagged square walls
    alone, before the square walls are carried (a square wall turning off a typed angled one takes its type)."""
    for w in slanted:
        w["side"] = "interior"
        best = None
        for tg in tags:
            at = tg.get("target") or tg["at"]
            d = _seg_dist(at, w["p0"], w["p1"])
            reach = w["t"] / 2 + (0.75 if tg.get("target") else TAG_REACH_FT)
            if d <= reach and (best is None or d < best[0]):
                best = (d, tg["label"])
        # untagged, it carries on the tagged wall it turns off at a corner by under 45 degrees (Yorktown A-1's P6
        # exterior wall: square, then skewed 10 degrees, one tag on the square run). Not by thickness: the angled
        # reader takes one face pair of an exterior assembly the square reader reads whole
        joined = None
        if not best:
            wx, wy = w["p1"][0] - w["p0"][0], w["p1"][1] - w["p0"][1]
            wl = math.hypot(wx, wy) or 1.0
            for o in walls:
                if o.get("type_from") != "tag":
                    continue
                (e0, e1), = _end_points(o)
                ox, oy = e1[0] - e0[0], e1[1] - e0[1]
                ol = math.hypot(ox, oy) or 1.0
                if abs(wx * ox + wy * oy) / (wl * ol) < math.cos(math.radians(45)):
                    continue                     # a partition teeing in square, not the wall turning on
                gap = min(math.dist(e, q) for e in (e0, e1) for q in (w["p0"], w["p1"]))
                if gap <= max(w["t"], o["t"]) + 0.5 and (joined is None or gap < joined[0]):
                    joined = (gap, o["type"])
        if best:
            w["type"], w["type_from"] = best[1], "tag"
        elif joined:
            w["type"], w["type_from"] = joined[1], "the tagged wall it turns off"
        elif tags_only:
            continue
        elif default:
            w["type"], w["type_from"] = default["label"], f"the set's note: {default['text'][:120]}"
        else:
            lf = collections.Counter()
            for o in walls:
                if o.get("side") == "interior" and o.get("type"):
                    lf[o["type"]] += o["a1"] - o["a0"]
            w["type"] = lf.most_common(1)[0][0] if lf else DEFAULT_INTERIOR["label"]
            w["type_from"] = "carried (option A)"


def _carried(r) -> bool:
    """typed by inference (option A, or a tagged type's thickness), not by a tag on the wall or its line"""
    return r["type_from"] == "carried (option A)" or r["type_from"].startswith("drawn at the thickness")


def _seg(w):
    (p, q), = _end_points(w)
    return p, q


def _seg_dist(p, a, b) -> float:
    ax, ay = a
    bx, by = b
    dx, dy = bx - ax, by - ay
    L2 = dx * dx + dy * dy
    t = 0.0 if L2 == 0 else max(0.0, min(1.0, ((p[0] - ax) * dx + (p[1] - ay) * dy) / L2))
    return math.hypot(p[0] - (ax + t * dx), p[1] - (ay + t * dy))


def plan_walls(walls: list[dict]) -> tuple[list[dict], int]:
    """The walls of the sheet's plan drawings (groups of touching walls), and how many groups were left out."""
    from shapely.geometry import LineString
    from shapely.strtree import STRtree
    if not walls:
        return [], 0
    geoms = [LineString(_seg(w)) for w in walls]
    tree = STRtree(geoms)
    parent = list(range(len(walls)))

    def find(i):
        while parent[i] != i:
            parent[i] = parent[parent[i]]
            i = parent[i]
        return i
    for i, g in enumerate(geoms):
        for j in tree.query(g.buffer(TOUCH_FT + walls[i]["t"])):
            if j != i and geoms[j].distance(g) <= TOUCH_FT + max(walls[i]["t"], walls[j]["t"]):
                parent[find(i)] = find(int(j))
    groups = collections.defaultdict(list)
    for i in range(len(walls)):
        groups[find(i)].append(i)
    lf = {k: sum(walls[i]["a1"] - walls[i]["a0"] for i in v) for k, v in groups.items()}

    def bbox(k):
        pts = [p for i in groups[k] for p in _seg(walls[i])]
        return (min(p[0] for p in pts), min(p[1] for p in pts), max(p[0] for p in pts), max(p[1] for p in pts))
    # a wing whose walls do not touch the main drawing's (an open stair, a lobby) is still that plan: it lies on or beside a
    # kept drawing's footprint (live 2026-10-19, Bank A-1.1: the second floor's west stair and lobby walls)
    # drawings: groups whose footprints, grown NEAR_PLAN_FT, overlap (a plan's wings, stair and lobby walls that do not
    # touch the rest) are one drawing; a drawing is kept when it holds a kept group
    ks = list(groups)
    bb = {k: bbox(k) for k in ks}
    dparent = {k: k for k in ks}

    def dfind(k):
        while dparent[k] != k:
            dparent[k] = dparent[dparent[k]]
            k = dparent[k]
        return k
    g = NEAR_PLAN_FT
    for i, k in enumerate(ks):
        for m in ks[i + 1:]:
            a_, b_ = bb[k], bb[m]
            if a_[0] - g <= b_[2] and b_[0] - g <= a_[2] and a_[1] - g <= b_[3] and b_[1] - g <= a_[3]:
                dparent[dfind(k)] = dfind(m)
    # a drawing is kept on its own LF against the largest drawing's, not one group against the largest group: a plan
    # split in two touching groups (Set E A101 once a tag box between them went before the merge) let the 50 LF of the
    # architect's logo box in the title block pass a fifth of the larger half
    dlf = collections.Counter()
    for k in ks:
        dlf[dfind(k)] += lf[k]
    top = max(dlf.values())
    kept_drawings = {d for d, v in dlf.items() if v >= max(GROUP_MIN_LF, GROUP_KEEP * top)}
    keep = {k for k in ks if dfind(k) in kept_drawings}
    drawing = {k: dfind(k) for k in keep}
    out = [dict(walls[i], group=drawing[k]) for k in keep for i in groups[k]]
    return out, len(groups) - len(keep)


def mark_exterior(walls: list[dict]) -> None:
    """side = 'exterior' when, on one side, most of the wall's probes (SAMPLES points along it, cast square to it) meet no
    other wall of its drawing within PROBE_FT; else 'interior'. One probe per wall let corridor and lobby walls out through
    a single unread storefront bay or an open lobby (Bank A-1.1); a footprint of the wall bodies only closes where
    the walls meet, which they often do not at corners and openings."""
    from shapely.geometry import LineString
    from shapely.strtree import STRtree
    geoms = [LineString(_seg(w)) for w in walls]
    tree = STRtree(geoms) if geoms else None
    for i, w in enumerate(walls):
        open_side = False
        for sign in (-1, 1):
            escaped = 0
            for k in range(SAMPLES):
                at = w["a0"] + (w["a1"] - w["a0"]) * (k + 0.5) / SAMPLES
                off = w["t"] / 2 + 0.3
                if w["axis"] == "h":
                    ray = LineString([(at, w["c"] + sign * off), (at, w["c"] + sign * PROBE_FT)])
                else:
                    ray = LineString([(w["c"] + sign * off, at), (w["c"] + sign * PROBE_FT, at)])
                if not any(j != i and walls[j]["group"] == w["group"] and geoms[j].intersects(ray) for j in tree.query(ray)):
                    escaped += 1
            if escaped >= ESCAPE_SHARE * SAMPLES:
                open_side = True
        w["side"] = "exterior" if open_side else "interior"


# ── 3. types ────────────────────────────────────────────────────────────────────────────────────────────────────────
def _shape(label: str) -> str:
    return re.sub(r"[A-Z]", "A", re.sub(r"\d", "9", label))


def sibling_labels(labels: set, lines_by_sheet: dict, plan_sheet: str) -> set:
    """Wall types the legend reader missed (Set E A601: S6B and S8C drawn as boxed details, not read as rows): a label
    shaped like the read ones (S6A -> A9A) that another sheet of the set prints on a line of its own."""
    shapes = {_shape(l) for l in labels} - {"A"}       # a bare letter's shape is every grid bubble's (Joplin G-111's A)
    if not shapes:
        return set()
    out = set()
    for sheet, lines in (lines_by_sheet or {}).items():
        if sheet == plan_sheet:
            continue
        for ln in lines or []:
            toks = _tokens(ln.get("text"))
            if len(toks) == 1 and _shape(toks[0]) in shapes and toks[0] not in labels:
                out.add(toks[0])
    return out


SUFFIXED = re.compile(r"^([A-Z])(\d{1,2})$")


def suffixed_labels(labels: set, lines: list[dict]) -> set:
    """A legend of bare-letter types sizes the studs by a numeric suffix on the plan's tag (Joplin G-111 note 2: "A3" is
    type A on 6" studs): the plan's tags, each a line of its own, of a bare-letter legend label and a number."""
    return {t for ln in lines or [] for t in [str(ln.get("text") or "").strip().upper()]
            if (m := SUFFIXED.match(t)) and m.group(1) in labels}


TAG_SIZE_TOL = 0.03             # a bare-letter tag's text height within this share of the plan's tags' own


def plan_tags(lines: list[dict], labels: set, fx: float, fy: float) -> list[dict]:
    """[{label, at (feet)}]: every place the plan prints a legend label as a tag (a whole line, or a token of a short line:
    "OFFICE SS-358" reads both the room and the tag)."""
    out = []
    for ln in lines or []:
        b = ln.get("bbox") or []
        if len(b) != 4:
            continue
        toks = _tokens(ln.get("text"))
        if not toks or len(toks) > 3 or any(SHEET_REF.match(t) for t in toks):
            continue        # "B2/ A-621": a section or elevation mark naming its sheet (Joplin A-101), not a wall tag
        for t in toks:
            # a bare-number type ("2", Buncombe A1.1) is a tag only as the whole line: "A1.1", a sheet reference on a
            # section or elevation marker, reads "1" as a token
            if (t in labels and (len(t) > 1 or len(toks) == 1)
                    and (not t.isdigit() or str(ln.get("text")).strip() == t)):
                cx, cy = _center(b)
                out.append({"label": t, "at": (cx * fx, cy * fy), "bbox": list(b)})
    # a bare letter is a wall tag only in the plan's tag lettering (Joplin A-101: the A3 / L / B partition tags 9.6 pt, the
    # A / B grid bubbles 11.1 pt, the A / K hexagon window marks 9.0 pt): the size most of the plan's tags are set in
    size = lambda tg: tg["bbox"][3] - tg["bbox"][1]
    ref = sorted(size(tg) for tg in out if len(tg["label"]) > 1) or sorted(size(tg) for tg in out)
    if ref:
        mid = ref[len(ref) // 2]
        out = [tg for tg in out if len(tg["label"]) > 1 or abs(size(tg) - mid) <= TAG_SIZE_TOL * mid]
    return out


LEADER_STRAIGHT_COS = 0.995     # pieces within ~6 deg of each other run on straight; a chain that turns at two short
LEADER_CHORD_FT = 1.2           # pieces (this long at most, OpeningEvidence's chords) is an arc drawn as chords, never
                                # a leader (Garrett A-1.1: the K2 tag's box touches door 227's swing, followed down to the
                                # south wall, longer than the true leader across to the 229B wall)
LEADER_BAND_FT = 0.75           # a line along a wall this thick or thinner, on or between its faces, is no leader
LEADER_ON_FT = 0.1              # a leader drawn across a wall runs on at least this far past both its faces...
LEADER_SQUARE = 0.1             # ...and this square to it (along / across): a door leaf or swing runs through at a slant


def leader_targets(source_dir, sheet_id: str, tags: list[dict], fx: float, fy: float, walls: list | None = None) -> None:
    """Where each tag's LEADER ends (Set E A101: a line from the tag box to a dot on the wall), in feet, as tg["target"].
    The tag's text can sit as near another wall as its own; the leader says which. A tag with no line leaving its box
    keeps only its position. A leader leaving two tags' boxes (a stack of tags over a wall's end, Office AE-100's C2
    over C1) is the tag's it starts nearest; each tag takes the longest of its own. With ``walls``, a line along a wall's
    face is never a leader."""
    import sheet_image
    m = 0.004
    found = []                                  # (tag index, leader length, end, start)
    for k, tg in enumerate(tags):
        x0, y0, x1, y1 = tg["bbox"]
        try:
            v = sheet_image.extract_sheet_vectors(source_dir, sheet_id, crop=(max(0, x0 - 0.04), max(0, y0 - 0.04),
                                                                             min(1, x1 + 0.04), min(1, y1 + 0.04)))
        except (FileNotFoundError, IndexError, ValueError, OSError):
            return
        segs = v.get("segs") or []
        lines = [tuple(segs[i:i + 4]) for i in range(0, len(segs) - 3, 4)]
        inside = lambda p: x0 - m <= p[0] <= x1 + m and y0 - m <= p[1] <= y1 + m
        for ax, ay, bx, by in lines:
            for p_in, p_out in (((ax, ay), (bx, by)), ((bx, by), (ax, ay))):
                if inside(p_in) and not inside(p_out):
                    # follow the leader on through any straight continuation (a leader drawn in pieces)
                    end, prev, bent = p_out, p_in, False
                    for _ in range(6):
                        nxt = next(((cx, cy) if math.dist((ex, ey), end) < 0.0008 else (ex, ey)
                                    for ex, ey, cx, cy in lines
                                    if (math.dist((ex, ey), end) < 0.0008 or math.dist((cx, cy), end) < 0.0008)
                                    and not inside((ex, ey)) and not inside((cx, cy))
                                    and math.dist(((cx, cy) if math.dist((ex, ey), end) < 0.0008 else (ex, ey)), end) > 0.0008),
                                   None)
                        if nxt is None or math.dist(nxt, p_in) <= math.dist(end, p_in):
                            break
                        turn = ((nxt[0] - end[0]) * (end[0] - prev[0]) + (nxt[1] - end[1]) * (end[1] - prev[1])) < \
                            LEADER_STRAIGHT_COS * math.dist(nxt, end) * math.dist(end, prev) and \
                            math.hypot((nxt[0] - end[0]) * fx, (nxt[1] - end[1]) * fy) <= LEADER_CHORD_FT
                        if turn and bent:
                            break               # bending again chord by chord: an arc, not a leader
                        bent, prev, end = bent or turn, end, nxt
                    L = math.dist(p_in, end)
                    if 0.003 < L < 0.06:
                        # a line running on out of the box's other side (a grid or centre line under the tag, Office
                        # AE-100's A1 on a column line) passes through it
                        ux, uy = (end[0] - p_in[0]) / L, (end[1] - p_in[1]) / L
                        through = any(inside(q_in) and not inside(q_out) and (q_out[0] - p_in[0]) * ux + (q_out[1] - p_in[1]) * uy < 0
                                      and abs((q_out[0] - p_in[0]) * uy - (q_out[1] - p_in[1]) * ux) < 0.0008
                                      for cx_, cy_, dx_, dy_ in lines
                                      for q_in, q_out in (((cx_, cy_), (dx_, dy_)), ((dx_, dy_), (cx_, cy_))))
                        found.append((k, L, end, p_in, through))
    owner = {}
    for k, L, end, p_in, _ in found:
        key = (round(p_in[0], 5), round(p_in[1], 5), round(end[0], 5), round(end[1], 5))
        bx0, by0, bx1, by1 = tags[k]["bbox"]
        d = (math.hypot(max(bx0 - p_in[0], 0, p_in[0] - bx1), max(by0 - p_in[1], 0, p_in[1] - by1)),
             math.dist(p_in, _center(tags[k]["bbox"])))
        if key not in owner or d < owner[key][0]:
            owner[key] = (d, k)
    def face(p, q):
        """the line runs along a wall, on a face or between them: a tag set in a wall's corner has the faces (and a
        centre line) start inside its box's margin (Office AE-100's C2 tag: its own wall's and the C1 wall's)"""
        (ax, ay), (bx, by) = (p[0] * fx, p[1] * fy), (q[0] * fx, q[1] * fy)
        for w in walls or ():
            if w["t"] > LEADER_BAND_FT:
                continue                         # a thick band holds more than its faces (a wall and the sink beside
                                                 # it, Jefferson Barracks A-401): a leader may run in it
            if w["axis"] == "h" and abs(ay - by) < 0.15:
                c, lo, hi = (ay + by) / 2, min(ax, bx), max(ax, bx)
            elif w["axis"] == "v" and abs(ax - bx) < 0.15:
                c, lo, hi = (ax + bx) / 2, min(ay, by), max(ay, by)
            else:
                continue
            if abs(c - w["c"]) <= w["t"] / 2 + 0.1 and min(hi, w["a1"]) - max(lo, w["a0"]) >= 0.5 * (hi - lo):
                return True
        return False
    def across(p, q):
        """where the line crosses a wall's centreline square to it (feet), from outside one face to outside the other: a
        leader drawn ACROSS its wall (Buncombe A1.1's flag tags). None: it crosses none."""
        (ax, ay), (bx, by) = (p[0] * fx, p[1] * fy), (q[0] * fx, q[1] * fy)
        for w in walls or ():
            if w["axis"] not in ("h", "v"):
                continue
            a0, b0, a1, b1 = (ay, ax, by, bx) if w["axis"] == "h" else (ax, ay, bx, by)   # across, along at each end
            out = w["t"] / 2 + LEADER_ON_FT
            if ((a0 - w["c"]) * (a1 - w["c"]) < 0 and min(abs(a0 - w["c"]), abs(a1 - w["c"])) > out
                    and abs(b1 - b0) <= LEADER_SQUARE * abs(a1 - a0)):
                s = (w["c"] - a0) / (a1 - a0)
                if w["a0"] <= b0 + s * (b1 - b0) <= w["a1"]:
                    return (ax + s * (bx - ax), ay + s * (by - ay))
        return None
    best = {}
    for k, L, end, p_in, through in found:
        key = (round(p_in[0], 5), round(p_in[1], 5), round(end[0], 5), round(end[1], 5))
        if owner[key][1] != k or face(p_in, end):
            continue
        # the longest line leaving the box, after any drawn square across a wall that does not run on out of the box's
        # far side (Buncombe A1.1: the counter line by the "2" in Lab 009, butting the outside wall, and a door leaf by
        # the "2" in Group Rm 004 outran the flags' leaders across their walls)
        at = None if through else across(p_in, end)
        rank = (at is not None, L)
        if k not in best or rank > best[k][0]:
            best[k] = (rank, at or (end[0] * fx, end[1] * fy))
    for k, (_, at) in best.items():
        tags[k]["target"] = at


def assign_types(walls: list[dict], tags: list[dict]) -> int:
    """Each tag types its nearest wall; the type runs on along that wall line across door-sized gaps. -> tags used."""
    used = 0
    for tg in tags:
        if tg.get("target"):            # the leader lands on its wall: that wall, if one is there
            # at a junction the wall the leader lands along, not the one whose end it touches; past a wall's end it
            # is no wall's (Office AE-100: A1 and B1 leaders on the existing north wall, drawn as fill, and at the
            # corridor wall typed the C1 partitions butting them)
            def lands(w):
                along = tg["target"][0] if w["axis"] == "h" else tg["target"][1]
                inset = min(TAG_END_FT, (w["a1"] - w["a0"]) / 4)
                return 0 if w["a0"] + inset <= along <= w["a1"] - inset else 1 if w["a0"] <= along <= w["a1"] else 2
            near = [(lands(w), d, k) for k, w in enumerate(walls)
                    for d in (_seg_dist(tg["target"], *_seg(w)),) if d <= w["t"] / 2 + 0.75]
            best = min(near, default=None)
            if best and best[0] == 2:
                continue
            best = best[1:] if best else None
            if best:
                w = walls[best[1]]
                w.setdefault("tagged", collections.Counter())[tg["label"]] += 1
                along = tg["target"][0] if w["axis"] == "h" else tg["target"][1]
                w.setdefault("tag_along", []).append((along, tg["label"]))
                used += 1
                continue
        best = min(((_seg_dist(tg["at"], *_seg(w)), k) for k, w in enumerate(walls)), default=None)
        reach = EXTERIOR_TAG_REACH_FT if best and walls[best[1]].get("side") == "exterior" else TAG_REACH_FT
        if best and best[0] <= reach + walls[best[1]]["t"] / 2:
            w = walls[best[1]]
            w.setdefault("tagged", collections.Counter())[tg["label"]] += 1
            along = tg["at"][0] if w["axis"] == "h" else tg["at"][1]
            w.setdefault("tag_along", []).append((along, tg["label"]))
            used += 1
    walls[:] = _split_at_tags(walls)
    for w in walls:
        if w.get("tagged"):
            w["type"] = w["tagged"].most_common(1)[0][0]
            w["type_from"] = "tag"
    # one wall LINE: same axis, centrelines within half a wall thickness (an exterior assembly read as two faces'
    # midlines sits a few inches off its neighbour piece; a rounding bucket split Set E's north wall in two)
    order = sorted(range(len(walls)), key=lambda k: (walls[k]["axis"], walls[k]["c"]))
    groups, cur = [], []
    for k in order:
        if cur and (walls[k]["axis"] != walls[cur[-1]]["axis"] or
                    walls[k]["c"] - walls[cur[-1]]["c"] > max(0.3, min(walls[k]["t"], walls[cur[-1]]["t"]) / 2)):
            groups.append(cur)
            cur = []
        cur.append(k)
    if cur:
        groups.append(cur)
    lines = {i: g for i, g in enumerate(groups)}
    for idx in lines.values():
        idx.sort(key=lambda k: walls[k]["a0"])
        for _ in range(2):          # both directions along the line
            for a, b in zip(idx, idx[1:]):
                wa, wb = walls[a], walls[b]
                outside = wa.get("side") == "exterior" and wb.get("side") == "exterior"
                if wb["a0"] - wa["a1"] > (EXTERIOR_CARRY_GAP_FT if outside else CARRY_GAP_FT) or \
                        (abs(wa["t"] - wb["t"]) > 0.15 and not outside):
                    continue
                if wa.get("type") and not wb.get("type"):
                    wb["type"], wb["type_from"] = wa["type"], "same wall line as a tag"
                elif wb.get("type") and not wa.get("type"):
                    wa["type"], wa["type_from"] = wb["type"], "same wall line as a tag"
    return used


# the set's own default: "INTERIOR WALL ASSEMBLY TYPE TO BE S6B UNLESS NOTED OTHERWISE" (Set E A101 note P),
# "ALL INTERIOR PARTITIONS TO BE TYPE P1 U.N.O."
DEFAULT_NOTE = re.compile(r"(INTERIOR\s+)?(?:WALLS?|PARTITIONS?)(?:\s+ASSEMBLY)?(?:\s+TYPES?)?\s+(?:TO\s+BE|SHALL\s+BE|ARE|IS)\s+"
                          r"(?:TYPE\s+)?([A-Z]{1,3}-?\d{0,3}[A-Z]{0,2})\s+(?:UNLESS\s+(?:NOTED|SHOWN|INDICATED)|U\.?N\.?O|U\.?O\.?N)", re.I)
THICK_OUTLIER = 1.4          # an untagged wall this many times the plan's typical partition is no default's


# ... "are" / "is" wraps too, and "UON" (unless otherwise noted) ends it as "UNO" does (Highline A3.01 note 1:
# "... Interior partitions are" / "type A1 UON.")
NOTE_HEAD = re.compile(r"(?:WALLS?|PARTITIONS?)(?:\s+ASSEMBLY)?(?:\s+TYPES?)?\s+(?:TO\s+BE|SHALL\s+BE|ARE|IS)\s*$", re.I)
# the note that leads with its condition and names the type last: "UNLESS NOTED OTHERWISE ON THE FLOOR PLAN, ALL INTERIOR
# DRYWALL PARTITIONS" / "INDICATED ON THE FLOOR PLAN DRAWING ARE TYPE 'A' PARTITIONS." (Joplin G-111 note 3); the
# same note for masonry ("ALL INTERIOR MASONRY PARTITIONS ... ARE TYPE 'B'", note 6) is no stud default
NOTE_TYPE_LAST = re.compile(r"\bARE\s+TYPE\s+['\"]?([A-Z]{1,3}-?\d{0,3}[A-Z]{0,2})['\"]?\s+(?:PARTITIONS?|WALLS?)\b", re.I)
NOTE_UNLESS = re.compile(r"UNLESS\s+(?:NOTED|SHOWN|INDICATED)|U\.?N\.?O\b|U\.?O\.?N\b", re.I)
NOTE_MASONRY = re.compile(r"\b(MASONRY|CMU|CONCRETE)\b", re.I)
NOTE_TAIL = re.compile(r"^\s*(?:TYPE\s+)?([A-Z]{1,3}-?\d{0,3}[A-Z]{0,2})\s+(?:UNLESS\s+(?:NOTED|SHOWN|INDICATED)|U\.?N\.?O|U\.?O\.?N)", re.I)


def note_default(lines_by_sheet: dict, labels: set) -> dict | None:
    """{label, text} of the set's 'interior walls are TYPE X unless noted' note, when X is a legend label. A note wraps:
    'P. ... INTERIOR WALL ASSEMBLY TYPE TO BE' / 'S6B UNLESS NOTED OTHERWISE.' is read as one across the wrap."""
    for sheet, lines in (lines_by_sheet or {}).items():
        lines = [ln for ln in lines or [] if len(ln.get("bbox") or []) == 4]
        for ln in lines:
            m = DEFAULT_NOTE.search(str(ln.get("text") or ""))
            if m and m.group(2).upper() in labels:
                return {"label": m.group(2).upper(), "text": m.group(0).strip(), "sheet": sheet}
            x0, y0, x1, y1 = ln["bbox"]
            h = max(y1 - y0, 1e-4)
            m = NOTE_TYPE_LAST.search(str(ln.get("text") or ""))
            if m and m.group(1).upper() in labels:
                prev = [up for up in lines if 0 < y0 - up["bbox"][1] <= 2.2 * h and abs(up["bbox"][0] - x0) < 2 * h]
                text = " ".join(str(t.get("text") or "").strip() for t in prev[:1] + [ln])
                if NOTE_UNLESS.search(text) and not NOTE_MASONRY.search(text):
                    return {"label": m.group(1).upper(), "text": text, "sheet": sheet}
            m = NOTE_TAIL.match(str(ln.get("text") or ""))
            if not m or m.group(1).upper() not in labels:
                continue
            for up in lines:
                ux0, uy0, ux1, uy1 = up["bbox"]
                if 0 < y0 - uy0 <= 2.2 * h and ux0 <= x1 and ux1 >= x0 and NOTE_HEAD.search(str(up.get("text") or "")):
                    return {"label": m.group(1).upper(), "text": f'{up["text"].strip()} {ln["text"].strip()}', "sheet": sheet}
    return None


def _split_at_tags(walls: list[dict]) -> list[dict]:
    """A wall line read as one run but tagged with two types (Set E A101: S8A over Utilities, S8C over the 911 room, one
    straight line) is two walls: cut it at the wall that tees in between the tags, else halfway, each part its tag."""
    out = []
    for w in walls:
        tags = sorted(w.get("tag_along") or [])
        if len({lab for _a, lab in tags}) < 2:
            out.append(w)
            continue
        joints = []
        for o in walls:
            if o is w or o["axis"] == w["axis"] or not (w["a0"] < o["c"] < w["a1"]):
                continue
            if min(abs(o["a0"] - w["c"]), abs(o["a1"] - w["c"])) <= w["t"] + o["t"]:
                joints.append(o["c"])
        cuts = []
        for (a, la), (b, lb) in zip(tags, tags[1:]):
            if la == lb:
                continue
            between = [j for j in joints if a < j < b]
            cuts.append(min(between, key=lambda j: abs(j - (a + b) / 2)) if between else (a + b) / 2)
        # a tag read off its wall's end (TAG_REACH_FT from it) lies past it: two such tags cut nothing of the wall
        # (Milwaukee A102: two finish tags 3 ft past a wall's end cut it at both, leaving a part running backwards)
        cuts = [c for c in cuts if w["a0"] < c < w["a1"]]
        # a cut never lands in an opening: it moves to the nearer edge, so one part keeps the door whole (Milwaukee
        # A102: the S3B / S3A cut fell halfway between the tags, inside door 116.1's 6'-4" pair, and the door was lost)
        for i, c in enumerate(cuts):
            for lo, hi in w.get("gaps") or []:
                if lo < c < hi:
                    cuts[i] = lo if c - lo <= hi - c else hi
        edges = [w["a0"]] + sorted(cuts) + [w["a1"]]
        for lo, hi in zip(edges, edges[1:]):
            part = dict(w, a0=lo, a1=hi)
            mine = [lab for a, lab in tags if lo <= a <= hi]
            part["tagged"] = collections.Counter(mine)
            part["tag_along"] = [(a, lab) for a, lab in tags if lo <= a <= hi]
            out.append(part)
    return out


def refine_thick(walls: list[dict], page: dict | None, pens: set | None, fx: float, fy: float) -> int:
    """An untagged interior wall read far thicker than the plan's typical partition is often a partition paired with a
    line beside it (a counter, a soffit, a glazing frame; Set E A101's 100-N at 16.8\", 101-W at 27.8\" against
    5.5\" partitions). When two strokes in the wall pens run along its band at the typical spacing, they are its
    faces: the wall is re-centred on them at that thickness. -> walls re-read"""
    if not page or not pens:
        return 0
    inner = sorted(w["t"] for w in walls if w["side"] == "interior")
    if not inner:
        return 0
    typical = inner[len(inner) // 2]
    W, H = page["W"], page["H"]
    sx, sy = W / fx, H / fy
    fixed = 0
    for w in walls:
        if w["side"] != "interior" or w.get("type") or w["t"] <= THICK_OUTLIER * typical:
            continue
        L = w["a1"] - w["a0"]
        lf_at, heavy = collections.defaultdict(float), collections.defaultdict(float)
        for x0, y0, x1, y1, pen in page["segs"]:
            p = page["pens"][pen]
            if (p["width_pt"], p["colour"]) not in pens:
                continue
            if w["axis"] == "h":
                if abs(y1 - y0) > 0.5:
                    continue
                across, a0, a1 = (y0 + y1) / 2 / sy, min(x0, x1) / sx, max(x0, x1) / sx
            else:
                if abs(x1 - x0) > 0.5:
                    continue
                across, a0, a1 = (x0 + x1) / 2 / sx, min(y0, y1) / sy, max(y0, y1) / sy
            if abs(across - w["c"]) <= w["t"] / 2 + 0.05:
                ov = min(a1, w["a1"]) - max(a0, w["a0"])
                if ov > 0:
                    lf_at[round(across, 2)] += ov
                    heavy[round(across, 2)] = max(heavy[round(across, 2)], p["width_pt"])
        lines_ = sorted(c for c, lf in lf_at.items() if lf >= 0.5 * L)
        # the wall's own faces are drawn in its heaviest pen (the 1.2 pt wall pen, not a 0.48 pt frame or counter line)
        pairs = [(heavy[ci] + heavy[cj], -abs((cj - ci) - typical), ci, cj) for i, ci in enumerate(lines_)
                 for cj in lines_[i + 1:] if 0.6 * typical <= cj - ci <= 1.4 * typical]
        if pairs:
            _h, _d, ci, cj = max(pairs)
            w["c"], w["t"] = (ci + cj) / 2, cj - ci
            fixed += 1
    return fixed


def carry_untyped(walls: list[dict], legend: dict | None, default: dict | None = None, slanted: list | None = None) -> list[dict]:
    """Every wall no tag reaches: an interior wall takes the set's own 'unless noted' type when the set states one
    (Set E A101 note P); a wall far thicker than the plan's typical partition matches no default and is left untyped
    with a Decision; anything else is option A: the type most tagged on that side of the building, else the stated
    default. -> the Decisions raised."""
    decisions = []
    # a wall at the building's edge but drawn at half the tagged exterior walls' thickness is a partition facing
    # something not drawn as wall (Set E A101: Dispatch Supervisor 112's walls against the existing building)
    ext_tagged = sorted(w["t"] for w in walls if w["side"] == "exterior" and w.get("type_from") == "tag")
    if ext_tagged:
        ext_t = ext_tagged[len(ext_tagged) // 2]
        for w in walls:
            if w["side"] == "exterior" and not w.get("type") and w["t"] < 0.6 * ext_t:
                w["side"], w["side_from"] = "interior", "thinner than the tagged exterior walls"
    if default:
        inner = sorted(w["t"] for w in walls if w["side"] == "interior")
        typical = inner[len(inner) // 2] if inner else None
        odd = []
        for w in walls:
            if w["side"] != "interior" or w.get("type"):
                continue
            if typical and w["t"] > THICK_OUTLIER * typical:
                odd.append(w)
                continue
            w["type"], w["type_from"] = default["label"], f"the set's note: {default['text'][:120]}"
        if odd:
            lf = sum(w["a1"] - w["a0"] for w in odd)
            for w in odd:
                w["type"], w["type_from"] = "UNTYPED", "untagged and thicker than any partition the note covers"
            decisions.append({"title": f"{len(odd)} untagged wall(s), {round(lf, 1)} LF, thicker than the noted default "
                                       f"{default['label']}: type not known", "carried": "UNTYPED", "lf": round(lf, 1),
                              "why": f"{round(odd[0]['t'] * 12, 1)}\" thick against a typical partition of "
                                     f"{round(typical * 12, 1)}\"; the note's {default['label']} does not fit",
                              "options": ["A: leave them out of framing (existing or by others)",
                                          "B: name the type for these walls and re-run framing"]})
    # an untagged wall turning a corner off a tagged one, ends meeting, at its thickness, is that wall carried on round
    # the corner (Yorktown A-1: the P6 east wall, continuous with the tagged skewed P6 north wall at the NE corner)
    # the angled reader takes one face pair of an exterior assembly the square reader reads whole: no thickness test
    tagged = [w for w in walls if w.get("type_from") == "tag"] + \
        [w for w in slanted or () if w.get("type_from") in ("tag", "the tagged wall it turns off")]
    for w in walls:
        if w.get("type") or w["axis"] not in ("h", "v"):
            continue
        for o in tagged:
            if o["axis"] == w["axis"] or o["axis"] != "a" and abs(o["t"] - w["t"]) > 0.2 * max(o["t"], w["t"]):
                continue
            reach = max(o["t"], w["t"]) / 2 + 0.5
            if any(math.dist(p, q) <= reach for p in _end_points(w)[0] for q in _end_points(o)[0]):
                w["type"], w["type_from"] = o["type"], "the tagged wall it turns off at a corner"
                break
    for side in ("exterior", "interior"):
        mine = [w for w in walls if w["side"] == side]
        loose = [w for w in mine if not w.get("type")]
        if not loose:
            continue
        lf_by = collections.Counter()       # how many walls of this side each type's tags name (not their LF: one
        for w in mine:                      # tag on a merged 30" assembly must not outweigh three on the real walls)
            if w.get("type") and w.get("type_from") == "tag":
                lf_by[w["type"]] += sum(w.get("tagged", {}).values()) or 1
        info = {t["label"]: t for t in (legend or {}).get("types", [])}

        def carriable(k):   # a type an untagged wall may be carried as: a described type that is ours. An EXISTING or
            t = info.get(k)  # by-others assembly is never carried onto a wall no tag names (Yorktown A-1: 488 LF of untagged
            if t is None:    # new partitions typed P9 "existing CMU & brick w/ existing furring" by thickness); a label
                return True  # with no build-up read is a mark, not a type. A tag on a wall itself still types that wall.
            return bool(t.get("text")) and not t.get("existing")
        lf_by = collections.Counter({k: v for k, v in lf_by.items() if carriable(k)})

        def outside(k):     # the legend files it under EXTERIOR WALL TYPES, or its build-up reads as an outside wall
            t = info.get(k) or {}
            return t.get("side") == "exterior" or (t.get("side") is None and bool(EXTERIOR_TEXT.search(t.get("text") or "")))
        fit = collections.Counter({k: v for k, v in lf_by.items() if outside(k) == (side == "exterior")})
        lf_by = fit or lf_by
        # a wall drawn at a tagged type's own thickness is that type (Set E: an untagged exterior wall is C8B, not the
        # S6C furring tagged at the restrooms); only a wall no tagged thickness fits takes the most tagged type
        thick_of = {}
        for k in lf_by:
            ts = sorted(w["t"] for w in mine if w.get("type") == k and w.get("type_from") == "tag")
            if ts:
                thick_of[k] = ts[len(ts) // 2]
        rest, by_thick = [], collections.defaultdict(float)
        for w in loose:
            # among the tagged types this thickness fits, the one the plan tags most (Office AE-100: C1 partitions and
            # B1 column furring both read 5.5"; C1 is tagged sixteen times, B1 twice)
            fits = [k for k in thick_of if abs(thick_of[k] - w["t"]) <= 0.2 * thick_of[k]]
            near = max(fits, key=lambda k: (lf_by[k], -abs(thick_of[k] - w["t"])), default=None)
            if near is not None:
                w["type"], w["type_from"] = near, f"drawn at the thickness of the walls tagged {near}"
                by_thick[near] += w["a1"] - w["a0"]
            else:
                rest.append(w)
        for k, lf in by_thick.items():          # inferred, not tagged: the estimator still decides
            why = f"drawn {round(thick_of[k] * 12, 1)}\" thick, as the {side} walls tagged {k} are"
            decisions.append({"title": f"{side.title()} walls with no type tag: {round(lf, 1)} LF typed {k} by thickness",
                              "carried": k, "lf": round(lf, 1), "why": why,
                              "options": [f"A: carry {k} ({why})", "B: name the type for these walls and re-run framing"]})
        loose = rest
        if not loose:
            continue
        if lf_by:
            carry, why = lf_by.most_common(1)[0][0], f"the {side} type tagged most on this plan"
        else:
            carry = (DEFAULT_EXTERIOR if side == "exterior" else DEFAULT_INTERIOR)["label"]
            why = ("no wall tag on this plan" + (" and no legend type to carry" if not legend else " reaches it") +
                   ": " + (DEFAULT_EXTERIOR if side == "exterior" else DEFAULT_INTERIOR)["text"])
        lf = sum(w["a1"] - w["a0"] for w in loose)
        for w in loose:
            w["type"], w["type_from"] = carry, "carried (option A)"
        decisions.append({"title": f"{side.title()} walls with no type tag: {round(lf, 1)} LF carried as {carry}",
                          "carried": carry, "lf": round(lf, 1), "why": why,
                          "options": [f"A: carry {carry} ({why})", "B: name the type for these walls and re-run framing"]})
    return decisions


# ── 4. height ───────────────────────────────────────────────────────────────────────────────────────────────────────
def wall_height(lines_by_sheet: dict) -> tuple[float, str, dict | None]:
    """(height_ft, source, decision or None) from the set's own TOP OF STUD / PLATE / WALL / FRAMING heights, else its
    ceiling heights, else DEFAULT_HEIGHT_FT as a Decision."""
    tops, ceilings = collections.Counter(), collections.Counter()
    for lines in lines_by_sheet.values():
        for ln in lines or []:
            for m in HEIGHT_TEXT.finditer(str(ln.get("text") or "")):
                inch = m.group(4) or "0"
                frac = 0.0
                if " " in inch:
                    whole, f = inch.split()
                    a, b = f.split("/")
                    frac, inch = float(a) / float(b), whole
                ft = int(m.group(3)) + (float(inch) + frac) / 12
                if not 7.0 <= ft <= 24.0:
                    continue
                (tops if m.group(1) else ceilings)[round(ft, 2)] += 1
    if tops:
        h = tops.most_common(1)[0][0]
        return h, f"the set's TOP OF wall/stud heights (most printed: {h:g} ft)", None
    if ceilings:
        h = ceilings.most_common(1)[0][0] + 0.5
        return h, f"the most printed ceiling height + 6\" to the structure above ({h:g} ft)", {
            "title": f"Wall height carried at {h:g} ft (ceiling height + 6\")", "carried": h,
            "why": "the set prints ceiling heights but no top of stud / wall height",
            "options": [f"A: {h:g} ft, partitions 6\" above the ceiling", "B: full height to the deck (give the height)"]}
    return DEFAULT_HEIGHT_FT, f"no height printed in the set: carried {DEFAULT_HEIGHT_FT:g} ft", {
        "title": f"Wall height carried at {DEFAULT_HEIGHT_FT:g} ft", "carried": DEFAULT_HEIGHT_FT,
        "why": "no top of stud, wall or ceiling height found in the set",
        "options": [f"A: {DEFAULT_HEIGHT_FT:g} ft", "B: give the wall height and re-run framing"]}


# A drawing drawn rotated on its sheet (an addition or a wing set at an angle) is read in its own square frame: the
# sheet's linework and text turned to square it, the whole square pipeline run there (faces, joins, dashes, ticks,
# assemblies, false walls, tees, openings, tags and leaders), its walls turned back. angled_walls stays for the angled
# walls that are scattered, not a drawing (Garrett A-1.1: the north addition, drawn at -6 deg, read by angled_walls
# alone as one face pair per wall, layers unmerged, no openings: 43% over on gross LF, 178 LF false).
FRAME_MIN_LF = 40.0              # angled walls at one angle (to within ANGLE_TOL_DEG) totalling this much ...
FRAME_MIN_WALLS = 4              # ...this many of them, running both ways square to each other, are a drawing
FRAME_HATCH_DEG = 4.0            # a skew this near 45 degrees is hatch's angle, never a drawing's (as _slant_faces)
FRAME_REACH_FT = 2.0             # an angled wall square to that frame this near its walls is one of them, read there


def _turn(p, deg: float, c) -> tuple:
    """p turned ``deg`` degrees about c (y down: + turns x toward y), as sheet_image.VIEW_ROTATION turns the page"""
    co, si = math.cos(math.radians(deg)), math.sin(math.radians(deg))
    x, y = p[0] - c[0], p[1] - c[1]
    return (c[0] + x * co - y * si, c[1] + x * si + y * co)


def _skew(ang: float) -> float:
    """an angle's offset from square, -45 .. 45 degrees"""
    return (ang + 45.0) % 90.0 - 45.0


def drawing_frame(slanted: list[dict], ft_per_pt: float) -> tuple | None:
    """(degrees, cx, cy page points): the turn that squares the drawing the angled walls make, about their middle;
    None when they are scattered single walls (too few, too little LF, or all running one way)."""
    if not slanted:
        return None
    bins = collections.Counter()
    for w in slanted:
        bins[round(_skew(w["ang"]))] += w["a1"] - w["a0"]
    peak = bins.most_common(1)[0][0]
    mine = [w for w in slanted if abs(_skew(w["ang"]) - peak) <= ANGLE_TOL_DEG]
    lf = sum(w["a1"] - w["a0"] for w in mine)
    ways = {round(((w["ang"] - _skew(w["ang"])) % 180.0) / 90.0) % 2 for w in mine}
    if lf < FRAME_MIN_LF or len(mine) < FRAME_MIN_WALLS or len(ways) < 2 or abs(peak) >= 45 - FRAME_HATCH_DEG:
        return None
    off = sum(_skew(w["ang"]) * (w["a1"] - w["a0"]) for w in mine) / lf
    cx = sum((w["p0"][0] + w["p1"][0]) / 2 * (w["a1"] - w["a0"]) for w in mine) / lf
    cy = sum((w["p0"][1] + w["p1"][1]) / 2 * (w["a1"] - w["a0"]) for w in mine) / lf
    return (-off, cx / ft_per_pt, cy / ft_per_pt)


def _with_rotated_drawing(source_dir, sheet_id: str, ft_per_pt: float, lines_by_sheet: dict, fx: float, fy: float,
                          frame: tuple, walls: list, slanted: list, decisions: list, used: int, record: dict | None = None) -> tuple:
    """The rotated drawing read in its square frame (drawing_frame), its walls turned back onto the sheet as angled runs
    (axis 'a', openings kept); the angled walls it reads again (or finds false) leave the sheet's own list.
    -> (walls, slanted, decisions, tags used)"""
    import sheet_image
    deg, cx, cy = frame
    W, H = fx / ft_per_pt, fy / ft_per_pt
    c_ft = (cx * ft_per_pt, cy * ft_per_pt)
    turned_lines = []
    for ln in lines_by_sheet.get(sheet_id) or []:
        b = ln.get("bbox") or []
        if len(b) == 4:
            mx, my = _turn((_center(b)[0] * W, _center(b)[1] * H), deg, (cx, cy))
            hw, hh = (b[2] - b[0]) / 2, (b[3] - b[1]) / 2
            ln = dict(ln, bbox=[mx / W - hw, my / H - hh, mx / W + hw, my / H + hh])
        turned_lines.append(ln)
    token = sheet_image.VIEW_ROTATION.set(frame)
    try:
        rec = record or {}
        got = _read_walls(source_dir, sheet_id, ft_per_pt, {**lines_by_sheet, sheet_id: turned_lines}, fx, fy,
                          legend=rec.get("legend"), default=rec.get("default"), marks=frozenset(rec.get("marks") or ()))
    finally:
        sheet_image.VIEW_ROTATION.reset(token)
    if not got["ok"] or not got["walls"]:
        return walls, slanted, decisions, used
    ends = [e for w in got["walls"] for e in _seg(w)]
    x0, x1 = min(e[0] for e in ends) - FRAME_REACH_FT, max(e[0] for e in ends) + FRAME_REACH_FT
    y0, y1 = min(e[1] for e in ends) - FRAME_REACH_FT, max(e[1] for e in ends) + FRAME_REACH_FT
    keep = []
    for w in slanted:
        m = _turn(((w["p0"][0] + w["p1"][0]) / 2, (w["p0"][1] + w["p1"][1]) / 2), deg, c_ft)
        if abs(_skew(w["ang"] + deg)) <= ANGLE_TOL_DEG and x0 <= m[0] <= x1 and y0 <= m[1] <= y1:
            continue
        keep.append(w)
    for w in got["walls"]:
        p, q = (_turn(e, -deg, c_ft) for e in _seg(w))
        keep.append(dict(w, axis="a", p0=p, p1=q, ang=math.degrees(math.atan2(q[1] - p[1], q[0] - p[0])) % 180))
    for d in got["decisions"]:
        decisions.append(dict(d, title=f"{d['title']} (the drawing set at {-deg:.1f} deg)"))
    return walls, keep, decisions, used + got["used"]


def _read_walls(source_dir, sheet_id: str, ft_per_pt: float, lines_by_sheet: dict, fx: float, fy: float,
                legend: dict | None = None, default: dict | None = None, marks: frozenset = frozenset()) -> dict:
    """The square-wall pipeline on the sheet as extract_sheet_vectors serves it (its own frame, or a rotated drawing's
    square frame under sheet_image.VIEW_ROTATION): walls, typed, openings read; the angled walls beside them."""
    found = []
    got = wall_faces(source_dir, sheet_id, ft_per_pt)
    if got is not None:
        mv, mh, _, _ = got
        wh, rest_h = merged_walls(mh, "h", fy, fx)
        wv, rest_v = merged_walls(mv, "v", fx, fy)
        found += wh + wv + pair_walls(rest_h, "h", fy, fx) + pair_walls(rest_v, "v", fx, fy)
    try:      # thin double-line walls the heavy-stroke reader misses (Restaurant A110's 2x framing, USDA A1.1)
        pl = page_lines(source_dir, sheet_id, fx, fy, ft_per_pt)
        found += [d for d in double_line_walls(pl["h"], "h") + double_line_walls(pl["v"], "v") if not half_over(d, found)]
    except (FileNotFoundError, IndexError, ValueError, OSError):
        pl = {"h": [], "v": []}
    # every reader's walls held to their two drawn faces: a lone grid, section or dimension line is never framed
    found = drop_crossing_lines(two_faced(found, pl), pl)
    evidence = OpeningEvidence(source_dir, sheet_id, fx, fy)
    if pl.get("fine") and not __import__("os").environ.get("FA_NOSTUB"):
        found += door_stub_walls(pl, evidence, found)
        import os; os.environ.get("FA_DBG") and print("DBGSTUB", sheet_id, fx, [(w["axis"], round(w["c"],2), round(w["t"],2), round(w["a0"],2), round(w["a1"],2)) for w in door_stub_walls(pl, evidence, [f for f in found if not f.get("stub")])])
    if not found:
        return {"ok": False, "why": "no readable wall linework on this sheet (a scan): trace the walls with trace_line"}
    plan_lines = lines_by_sheet.get(sheet_id) or []
    text_at = [(_center(ln["bbox"])[0] * fx, _center(ln["bbox"])[1] * fy) for ln in plan_lines if len(ln.get("bbox") or []) == 4]
    kept = drop_existing(found, source_dir, sheet_id, fx, fy)
    existing, found = [w for w in found if not any(w is k for k in kept)], kept
    existing_lf = sum(w["a1"] - w["a0"] for w in existing)       # grey-fill existing walls the plan keeps (not framed)
    found = drop_lined(found, source_dir, sheet_id, fx, fy)
    found = drop_beside(found, source_dir, sheet_id, fx, fy)
    walls = drop_false_walls(merge_assemblies(drop_tag_boxes(found, text_at)), text_at, pl)
    walls, unfilled = drop_unfilled(walls, fill_area(source_dir, sheet_id, ft_per_pt))
    walls, left_out = plan_walls(walls)
    # the plan drawing is found with its existing walls (they hold the new ones together); only then are they left out
    legend_swatch = False
    if walls and new_walls_filled(source_dir, sheet_id, plan_lines):
        before = sum(w["a1"] - w["a0"] for w in walls)
        walls = new_parts(walls, source_dir, sheet_id, fx, fy)
        legend_swatch = True        # the legend's filled NEW WALL / outlined EXISTING WALL swatches were honoured
        existing_lf += max(0.0, before - sum(w["a1"] - w["a0"] for w in walls))
    if not walls:
        return {"ok": False, "why": "no paired wall faces on this sheet: trace the walls with trace_line"}
    walls = join_wall_lines(walls, evidence, existing)
    if pl.get("fine"):
        door_pier_ends(pl, evidence, walls)
    mark_exterior(walls)
    plan_codes = collections.Counter(t for ln in plan_lines for t in _tokens(ln.get("text")) if len(_tokens(ln.get("text"))) <= 3)
    given = legend          # the project record's wall types (read once at index time), when the caller has them
    sched = None if given else stud_schedule(lines_by_sheet)
    sched_tags = composite_tags(plan_tags(plan_lines, {t["label"] for t in sched["types"]}, fx, fy), plan_lines, sched,
                                fx, fy) if sched else []
    if len(sched_tags) >= 3:     # the plan tags its walls from the stud type schedule's parts (LongHorn A1.2)
        legend, tags, labels = sched, sched_tags, {t["label"] for t in sched["types"]}
    else:
        legend = given or legend_types(lines_by_sheet, plan_codes) or legend_types(lines_by_sheet)
        if legend and marks:     # the set's door / window marks (the record's openings) are never wall types
            legend = {**legend, "types": [t for t in legend["types"] if t["label"] not in marks]}
        labels = {t["label"] for t in (legend or {}).get("types", [])}
        labels |= sibling_labels(labels, lines_by_sheet, sheet_id) | suffixed_labels(labels, plan_lines)
        tags = plan_tags(plan_lines, labels, fx, fy) if labels else []
    # a legend printed on this very sheet: its labels are not tags on walls
    if legend and legend["sheet"] == sheet_id:
        lab_at = [_center(ln["bbox"]) for ln in plan_lines if LEGEND_TITLE.search(ln.get("text") or "")]
        tags = [t for t in tags if not any(math.dist((t["at"][0] / fx, t["at"][1] / fy), c) < 0.02 for c in lab_at)]
    try:
        import linear_networks as _ln
        from canvas_export import _parse_key
        _name, _page_no = _parse_key(sheet_id)
        walls, off_layer = drop_off_layer(walls, _framed(_ln.read_page(Path(source_dir) / Path(_name).name, _page_no)), fx, fy)
    except (OSError, IndexError, ValueError):
        off_layer = 0
    left_out += off_layer
    leader_targets(source_dir, sheet_id, tags, fx, fy, walls)
    used = assign_types(walls, tags)
    tagged_on = []
    if not tags and labels:      # the walls are tagged on another sheet of the set (Bank: A-1.1, not A-1.0)
        for sh, ls in lines_by_sheet.items():
            n = sum(1 for ln in ls or [] if len(_tokens(ln.get("text"))) <= 3 and labels & set(_tokens(ln.get("text"))))
            if sh != sheet_id and n >= 5:
                tagged_on.append((n, sh))
        tagged_on = [sh for _, sh in sorted(tagged_on, reverse=True)]
    walls, off_pen, pens, page = keep_wall_pens(source_dir, sheet_id, walls, fx, fy)
    left_out += off_pen
    slanted = angled_walls(page, pens, fx, fy, walls)
    labels = {t["label"] for t in (legend or {}).get("types", [])}
    # a note's type the legend reader missed still counts when the set prints that label elsewhere (A601's S6B)
    printed = {tok for lines in (lines_by_sheet or {}).values() for ln in lines or []
               for tok in _tokens(ln.get("text")) if len(str(ln.get("text") or "")) <= 40}
    default = default or note_default(lines_by_sheet, labels | printed)
    refine_thick(walls, page, pens, fx, fy)
    _type_slanted(slanted, tags, walls, default, tags_only=True)
    decisions = carry_untyped(walls, legend, default, slanted)
    _type_slanted(slanted, tags, walls, default)
    glazing_gaps(walls, page, fx, fy)
    narrow_gaps(walls, pl, evidence)
    openings_of(walls)
    return {"ok": True, "walls": walls, "slanted": slanted, "legend": legend, "tags": tags, "used": used,
            "left_out": left_out, "tagged_on": tagged_on, "decisions": decisions, "page": page, "unfilled": unfilled,
            "existing_lf": round(existing_lf, 1), "legend_swatch": legend_swatch}


# ── takeoff ─────────────────────────────────────────────────────────────────────────────────────────────────────────

# ── existing vs new (renovation sets) ────────────────────────────────────────────────────────────────────────────────
# A renovation plan draws the building that stays and the walls that are added in the same pens. The readers above honour
# the plan's own marks where they can read them (a grey poche, a legend that fills NEW WALL and outlines EXISTING WALL).
# When none of that was read and the set says it is a renovation, every wall suggested may be one that already stands:
# the result says so, with the evidence, instead of presenting 962 LF of "framing" as new work (USDA Building 63 AE101).
HATCH_MIN_RUNS = 8              # this many parallel angled runs at an even spacing are a hatch, not walls
HATCH_SPACING_FT = 8.0          # a hatch's pitch: wall faces 2" to 16" apart come in pairs, never this evenly in one family
HATCH_EVEN = 0.3                # gaps within this fraction of the median gap are even


def drop_hatch(slanted: list[dict]) -> tuple[list[dict], list[dict]]:
    """(kept, hatch): angled runs minus those that are one family of parallel lines at an even pitch. A hatch fill (Office
    AE-100's "area not in contract": 56 angled runs, 1,052 LF, 38% of what the tool listed) reads as angled walls. Walls at
    an angle come as two perpendicular families or a few runs, and a rotated drawing is read in its own square frame first."""
    groups: dict[int, list] = collections.defaultdict(list)
    for w in slanted:
        (x0, y0), (x1, y1) = _seg(w)
        ang = math.degrees(math.atan2(y1 - y0, x1 - x0)) % 180.0
        groups[int(round(ang)) % 180].append((w, ang, (x0, y0)))
    hatch_ids = set()
    for k, grp in groups.items():
        if len(grp) < HATCH_MIN_RUNS:
            continue
        # a sawtooth or zigzag wall (MSU Reid A131: 14 + 14 runs at 45 / 135 degrees) is two families, each evenly pitched
        # and none a hatch: only a lone family of parallel runs is one (a cross-hatch is left alone, never guessed)
        if any(len(groups.get((k + d) % 180, [])) >= HATCH_MIN_RUNS // 2 for d in (88, 89, 90, 91, 92)):
            continue
        ang = math.radians(sum(g[1] for g in grp) / len(grp))
        nx, ny = -math.sin(ang), math.cos(ang)
        offs = sorted(g[2][0] * nx + g[2][1] * ny for g in grp)
        gaps = [b - a for a, b in zip(offs, offs[1:]) if b - a > 0.05]
        if len(gaps) < HATCH_MIN_RUNS - 2:
            continue
        med = sorted(gaps)[len(gaps) // 2]
        even = sum(1 for g in gaps if abs(g - med) <= HATCH_EVEN * med) / len(gaps)
        if med <= HATCH_SPACING_FT and even >= 0.7:
            hatch_ids |= {id(g[0]) for g in grp}
    return [w for w in slanted if id(w) not in hatch_ids], [w for w in slanted if id(w) in hatch_ids]


EXISTING_MARK = re.compile(r"\bEXIST(?:ING|\.)?\b|\(E\)|\bTO\s+REMAIN\b|\bEX\.?\s+(?:WALL|PARTITION)", re.I)
NEW_MARK = re.compile(r"\bNEW\s+(?:WALLS?|PARTITIONS?|CONSTRUCTION|WORK)\b|\(N\)", re.I)
RENOVATION_TITLE = re.compile(r"\b(?:RENOVATION|REMODEL|MODERNIZATION|ALTERATIONS?|REHABILITATION|MODIFICATIONS?|DEMOLITION|"
                              r"DEMO\s+PLAN|REFURBISH|UPGRADE|REPLACEMENT)\b", re.I)
EXISTING_THICK_IN = 9.0          # a run this thick (inches) on a renovation sheet is likely an existing wall (Office AE-100: 12 in grey bands vs 4.8 in new partitions)
WARN_EXISTING_MARKS = 3          # this many "existing" notes on the plan sheet, or one demolition sheet, make it a renovation


DEMOLITION_TITLE = re.compile(r"\bDEMOLITION\b.*\b(?:PLANS?|ELEVATIONS?|SECTIONS?)\b|\bDEMO\s+PLANS?\b|\bGENERAL\s+DEMOLITION\s+NOTES\b", re.I)


def demolition_titles(plan: list) -> list:
    """The sheet's own lines that name it a demolition plan / elevation / ceiling plan (its general demolition notes too)"""
    return [ln.get("text") for ln in plan if len(ln.get("text") or "") <= 80 and DEMOLITION_TITLE.search(ln.get("text") or "")]


def existing_check(lines_by_sheet: dict, sheet_id: str, existing_lf: float, legend_swatch: bool, listed_lf: float = 0.0) -> dict:
    """{status, message, evidence}. ``legend_honoured``: the plan's own existing-wall marks were read and those walls left
    out (existing_lf). ``warn``: a renovation set with no mark read, so any wall here may already stand. ``new_work``:
    nothing says renovation."""
    plan = lines_by_sheet.get(sheet_id) or []
    plan_existing = [ln.get("text") for ln in plan if EXISTING_MARK.search(ln.get("text") or "")]
    plan_new = [ln.get("text") for ln in plan if NEW_MARK.search(ln.get("text") or "")]
    set_titles = [t for sh, ls in lines_by_sheet.items() for t in (ln.get("text") or "" for ln in ls or [])
                  if len(t) <= 80 and RENOVATION_TITLE.search(t)]
    evidence = {"existing_notes_on_sheet": len(plan_existing), "new_notes_on_sheet": len(plan_new),
                "renovation_words_in_set": len(set_titles), "existing_lf_left_out": round(existing_lf, 1),
                "legend_swatch_read": legend_swatch}
    renovation = len(plan_existing) >= WARN_EXISTING_MARKS or bool(set_titles) and bool(plan_existing)
    share = existing_lf / (existing_lf + listed_lf) if existing_lf + listed_lf else 0.0
    evidence["demolition_sheet"] = demo = bool(demolition_titles(plan))
    if demo:
        return {"status": "warn", "evidence": evidence,
                "message": ("Renovation set: these may be existing walls. This is a demolition sheet: every wall drawn on it "
                            "is existing (to remain or to be removed), so none of it is new framing. Frame from the new "
                            "construction plan instead.")}
    if legend_swatch:
        return {"status": "legend_honoured", "evidence": evidence,
                "message": (f"Existing walls left out ({existing_lf:.1f} LF), read from the legend's filled NEW WALL / outlined "
                            "EXISTING WALL. Only new walls are suggested.")}
    if renovation:
        left = (f" {existing_lf:.1f} LF drawn as grey fill (an existing wall, or an area not in contract) were left out, "
                f"{share:.0%} of the walls on the sheet; that does not say the rest is new.") if existing_lf > 0 else ""
        return {"status": "warn", "evidence": evidence,
                "message": ("Renovation set: these may be existing walls. This sheet marks existing work "
                            f"({len(plan_existing)} note(s)) and no line style, hatch or fill that tells all the new walls from the "
                            f"existing ones could be read, so the walls drawn are listed as found.{left} Check each against the "
                            "legend and the demolition plan before it goes in the bid.")}
    return {"status": "new_work", "evidence": evidence, "message": ""}


def takeoff(source_dir, sheet_id: str, ft_per_pt: float, lines_by_sheet: dict, height_ft: float | None = None,
            doors: list[dict] | None = None, record: dict | None = None, exclude_norm: list | None = None) -> dict:
    """The sheet's walls by type, every wall counted (except runs inside ``exclude_norm`` boxes: the sheet's viewport scales,
    measured separately at their own scale). ``lines_by_sheet``: sheet -> [{text, bbox}] for the whole set (text
    layer + index lines), the plan's own entry under ``sheet_id``. ``doors``: [{mark, at (page fractions), w_ft, h_ft}].
    ``record``: the project record's framing facts, read once at index time (project_record.wall_types.framing_inputs):
    {legend, default, height_ft, height_source, height_decision, marks}; with it only the plan's own text is needed."""
    import sheet_image
    if not ft_per_pt:
        return {"ok": False, "why": "set and confirm this sheet's scale first"}
    try:
        meta = sheet_image.extract_sheet_vectors(source_dir, sheet_id, crop=(0, 0, 0.001, 0.001))
    except (FileNotFoundError, IndexError, ValueError, OSError):
        return {"ok": False, "why": "sheet not found in this project's plans"}
    fx, fy = meta["page_pt"][0] * ft_per_pt, meta["page_pt"][1] * ft_per_pt
    rec = record or {}
    got = _read_walls(source_dir, sheet_id, ft_per_pt, lines_by_sheet, fx, fy, legend=rec.get("legend"),
                      default=rec.get("default"), marks=frozenset(rec.get("marks") or ()))
    if not got["ok"]:
        return got
    walls, slanted, decisions = got["walls"], got["slanted"], got["decisions"]
    legend, tags, used, left_out, tagged_on = got["legend"], got["tags"], got["used"], got["left_out"], got["tagged_on"]
    unfilled = got.get("unfilled") or []
    frame = drawing_frame(slanted, ft_per_pt)
    if frame:
        walls, slanted, decisions, used = _with_rotated_drawing(source_dir, sheet_id, ft_per_pt, lines_by_sheet, fx, fy,
                                                                frame, walls, slanted, decisions, used, record=rec)
    if height_ft:
        h, h_src, h_dec = height_ft, "given", None
    elif rec.get("height_ft"):
        h, h_src, h_dec = float(rec["height_ft"]), str(rec.get("height_source") or "the project record"), rec.get("height_decision")
    else:
        h, h_src, h_dec = wall_height(lines_by_sheet)
    if h_dec:
        decisions.append(h_dec)
    by_label = {t["label"]: t for t in (legend or {}).get("types", [])}
    by_label.setdefault(DEFAULT_INTERIOR["label"], DEFAULT_INTERIOR)
    by_label.setdefault(DEFAULT_EXTERIOR["label"], DEFAULT_EXTERIOR)
    # openings: each scheduled door tag on the plan opens its nearest wall (board deduction, jambs, header)
    ops = collections.Counter()
    op_w = collections.defaultdict(float)
    skipped = 0
    if exclude_norm:
        import viewports
        keep = lambda w: not viewports.line_inside(exclude_norm, [[_seg(w)[0][0] / fx, _seg(w)[0][1] / fy], [_seg(w)[1][0] / fx, _seg(w)[1][1] / fy]])  # noqa: E731
        before = len(walls) + len(slanted)
        walls, slanted = [w for w in walls if keep(w)], [w for w in slanted if keep(w)]
        skipped = before - len(walls) - len(slanted)
    every = walls + slanted
    for d in doors or []:
        at = (d["at"][0] * fx, d["at"][1] * fy)
        best = min(((_seg_dist(at, *_seg(w)), k) for k, w in enumerate(every)), default=None)
        if best and best[0] <= 4.0:
            ty = every[best[1]]["type"]
            ops[ty] += 1
            op_w[ty] += float(d.get("w_ft") or 3.0)
    unread = []
    runs, types = [], []
    slanted, hatch = drop_hatch(slanted)
    walls = walls + slanted
    for w in walls:
        p, q = _seg(w)
        gross = w["a1"] - w["a0"]
        runs.append({"type": w["type"], "type_from": w["type_from"], "side": w["side"], "axis": w["axis"],
                     "length_ft": round(gross, 2), "openings_ft": w.get("openings_ft") or [],
                     "net_ft": round(max(0.0, gross - sum(w.get("openings_ft") or [])), 2),
                     "thickness_in": round(w["t"] * 12, 1),
                     # where each opening lies along the run, as fractions of it from its first point
                     **({"openings_along": [[round((lo - w["a0"]) / gross, 4), round((hi - w["a0"]) / gross, 4)]
                                            for lo, hi in w.get("openings_at") or []]}
                        if gross > 0 and (w["axis"] != "a" or "openings_at" in w) else {}),
                     "line_norm": [[round(p[0] / fx, 6), round(p[1] / fy, 6)], [round(q[0] / fx, 6), round(q[1] / fy, 6)]]})
    chk = existing_check(lines_by_sheet, sheet_id, got.get("existing_lf") or 0.0, bool(got.get("legend_swatch")),
                         sum(r["length_ft"] for r in runs))
    if chk["status"] == "warn":      # a second signal, from the drawing: thick runs are likely existing (never auto-dismissed)
        for r in runs:
            if r["thickness_in"] >= EXISTING_THICK_IN:
                r["likely_existing"] = f"wall {r['thickness_in']:g} in thick"
        thick = [r for r in runs if r.get("likely_existing")]
        chk["evidence"]["thick_runs"], chk["evidence"]["thick_lf"] = len(thick), round(sum(r["length_ft"] for r in thick), 1)
    for label in sorted({r["type"] for r in runs}):
        mine = [r for r in runs if r["type"] == label]
        t = by_label.get(label, {})
        lf = round(sum(r["length_ft"] for r in mine), 1)
        spacing = t.get("spacing_in") or 16.0
        n_ops = ops.get(label, 0)
        studs = sum(math.ceil(r["length_ft"] * 12 / spacing) + 1 for r in mine) + 4 * n_ops
        sides = t.get("board_sides") if t.get("board_sides") is not None else 2
        text = t.get("text") or ""
        masonry_only = bool(re.search(r"\bC\.?M\.?U\b|MASONRY", text, re.I)) and not re.search(r"STUD", text, re.I)
        if legend and label in {x["label"] for x in legend["types"]} and not t.get("board_sides") and not masonry_only:
            # the legend's build-up for this type was not read: board on both faces inside, the inner face outside
            inside = sum(r["length_ft"] for r in mine if r["side"] == "interior") >= 0.5 * lf
            sides = 2 if inside else 1
            unread.append((label, sides))
        board = max(0.0, lf * h - op_w.get(label, 0.0) * 7.0) * sides
        types.append({"label": label, "text": t.get("text", ""), "stud_in": t.get("stud_in"), "spacing_in": spacing,
                      "board_sides": sides, "runs": len(mine), "lf": lf,
                      "lf_net": round(sum(r["net_ft"] for r in mine), 1),
                      "openings_drawn": sum(len(r["openings_ft"]) for r in mine),
                      "openings_drawn_ft": round(sum(sum(r["openings_ft"]) for r in mine), 1),
                      "lf_tagged": round(sum(r["length_ft"] for r in mine if not _carried(r)), 1),
                      "lf_carried": round(sum(r["length_ft"] for r in mine if _carried(r)), 1),
                      "exterior_lf": round(sum(r["length_ft"] for r in mine if r["side"] == "exterior"), 1),
                      "openings": n_ops, "studs": studs, "track_lf": round(2 * lf, 1), "stud_length_ft": h,
                      "board_sf": round(board, 1), "ours": not t.get("existing")})
    if unread:
        decisions.append({"title": "Board on " + ", ".join(f"{k} ({n} side{'s' if n > 1 else ''})" for k, n in unread)
                                   + ": the legend's build-up for these types names no board sides",
                          "carried": {k: n for k, n in unread},
                          "why": "the wall legend draws these types but their layers were not read off it",
                          "options": ["A: board on both faces of an interior type, the inner face of an exterior type",
                                      "B: read the types off the legend sheet and give the sides"]})
    out_viewports = {"viewport_runs_skipped": skipped} if skipped else {}
    return {**out_viewports, "ok": True, "method": "wall linework + wall tags",
            "existing_check": chk,
            "legend": ({"sheet": legend["sheet"], "title": legend["title"],
            "types": [{k: t.get(k) for k in ("label", "text", "stud_in", "spacing_in", "board_sides")} for t in legend["types"]]}
            if legend else None),
            "types": types, "runs": runs, "height_ft": h, "height_source": h_src, "decisions": decisions,
            **({"hatch_left_out": {"runs": len(hatch), "lf": round(sum(w["a1"] - w["a0"] for w in hatch), 1),
                "why": "parallel angled lines at an even pitch: a hatch fill (an area not in contract, a section pattern), not walls"}}
               if hatch else {}),
            "tags_found": len(tags), "tags_used": used, "drawings_left_out": left_out, "tagged_on": tagged_on,
            **({"unfilled_left_out": {
                "runs": len(unfilled), "lf": round(sum(w["a1"] - w["a0"] for w in unfilled), 1),
                "why": ("drawn as two thin lines with no fill on a plan that fills its walls: casework, counters, a "
                        "platform or furniture outline, or a glass front; not framed. Name them with their LF"),
                "at": [[[round(p[0] / fx, 4), round(p[1] / fy, 4)] for p in _seg(w)] for w in unfilled][:40]}}
               if unfilled else {}),
            "total_lf": round(sum(r["length_ft"] for r in runs), 1),
            "total_lf_net": round(sum(r["net_ft"] for r in runs), 1),
            "exterior_lf": round(sum(r["length_ft"] for r in runs if r["side"] == "exterior"), 1),
            "assumptions": ["a wall is two parallel faces 2\" to 16\" apart, both drawn along the run (a single line is a grid, "
                            "section or dimension line, never framed); straight runs, square to the sheet or at an angle "
                            "(axis 'a'); a curved wall is not read",
                            "lf runs through door and window openings (gross); lf_net takes out every opening drawn in the "
                            "wall (a break in both faces no wall crosses); each scheduled door tag on a wall deducts its "
                            "width x 7 ft of board and adds 4 jamb studs",
                            "a tag types the wall it sits on and the wall line on across door gaps; walls no tag reaches are "
                            "carried as option A (see decisions)",
                            "studs at the type's spacing (16\" o.c. where none is stated) + 1 per run; track = 2 x LF",
                            f"board = LF x {h:g} ft x the type's sides ({h_src})"]}
