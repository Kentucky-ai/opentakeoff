"""Resolve what a person names to record entities, for every set: rooms by number (A206, a-206, 206), by name with level
words ("the second-floor break room"), by range ("A104-A107", "101 through 105") and by group ("second-floor offices",
"the restrooms"); doors by mark, list and range; codes in any spelling (CPT1 / CPT-1 / CPT 1) and by family prefix
("the LVT"). Every miss returns candidates. Near keys (PTF-2 / PFT-2, PBT-1 / PTB-1) are found between any two codes the
record holds, so an answer never drops a one-letter twin. Nothing here reads a drawing: the record's entities only."""
from __future__ import annotations

import re

from .schema import canonical, printed

# level words → the record's level ids (sheets.py writes L1, L2, … and B1 for basements)
_ORD = {"first": 1, "1st": 1, "one": 1, "ground": 1, "main": 1, "second": 2, "2nd": 2, "two": 2, "third": 3,
        "3rd": 3, "three": 3, "fourth": 4, "4th": 4, "four": 4, "fifth": 5, "5th": 5, "five": 5}
_LEVEL = re.compile(r"\b(first|1st|second|2nd|third|3rd|fourth|4th|fifth|5th|ground|main)[\s-]*(?:floor|level|story|storey|fl\.?)\b"
                    r"|\b(?:level|floor|lvl|story|storey)\s*[-#]?\s*(\d|one|two|three|four|five)\b"
                    r"|\b(basement|lower\s+level|cellar)\b|\b(upstairs|downstairs|upper\s+floor|lower\s+floor)\b", re.I)

# room groups: a word a person uses for a kind of room → the printed names that kind takes on plans
GROUPS = {
    "restroom": ("RESTROOM", "TOILET", "TLT", "RR", "MEN", "WOMEN", "MENS", "WOMENS", "UNISEX", "BATH", "BATHROOM",
                 "WASHROOM", "LAV", "LAVATORY", "W.C.", "WC"),
    "office": ("OFFICE", "OFF", "OFFICES"),
    "classroom": ("CLASSROOM", "CLASS", "CLASSRM"),
    "lab": ("LAB", "LABORATORY"),
    "corridor": ("CORRIDOR", "CORR", "HALL", "HALLWAY", "CIRCULATION"),
    "storage": ("STORAGE", "STOR", "STORE", "STOREROOM", "CLOSET", "CLOSETS", "CLO"),
    "janitor": ("JANITOR", "JAN", "J.C.", "JC", "CUSTODIAL", "MOP"),
    "mechanical": ("MECHANICAL", "MECH", "MECH."),
    "electrical": ("ELECTRICAL", "ELEC", "ELECTRIC", "ELEC."),
    "conference": ("CONFERENCE", "CONF", "CONF.", "MEETING", "BOARDROOM"),
    "lobby": ("LOBBY", "VESTIBULE", "ENTRY", "FOYER", "RECEPTION"),
    "break room": ("BREAK", "BREAK ROOM", "BREAKROOM", "LOUNGE", "KITCHEN", "KITCHENETTE"),
    "stair": ("STAIR", "STAIRS", "STAIRWELL"),
    "elevator": ("ELEV", "ELEV.", "ELEVATOR"),
}
_GROUP_WORDS = {"restrooms": "restroom", "restroom": "restroom", "bathrooms": "restroom", "bathroom": "restroom",
                "toilets": "restroom", "toilet rooms": "restroom", "toilet": "restroom", "washrooms": "restroom",
                "offices": "office", "office": "office", "classrooms": "classroom", "classroom": "classroom",
                "labs": "lab", "lab": "lab", "laboratories": "lab", "corridors": "corridor", "corridor": "corridor",
                "hallways": "corridor", "hallway": "corridor", "halls": "corridor", "storage rooms": "storage",
                "storage": "storage", "closets": "storage", "janitor closets": "janitor", "janitor": "janitor",
                "mechanical rooms": "mechanical", "electrical rooms": "electrical", "conference rooms": "conference",
                "conference room": "conference", "lobbies": "lobby", "lobby": "lobby", "break room": "break room",
                "break rooms": "break room", "breakroom": "break room", "stairs": "stair", "stairwells": "stair",
                "elevators": "elevator"}
_PLURAL_GROUP = re.compile(r"\b(" + "|".join(sorted((w for w in _GROUP_WORDS if w.endswith("s")), key=len, reverse=True))
                           + r")\b", re.I)
_ALL_ROOMS = re.compile(r"\b(?:all|every|each)\s+(?:the\s+)?rooms?\b|\bthe\s+rooms\b|\bevery\s+space\b", re.I)

ROOM_NO = r"[A-Z]{0,3}-?\d{1,4}[A-Z]?"
_RANGE = re.compile(r"\b(" + ROOM_NO + r")\s*(?:-|–|—|to|thru|through|until)\s*(" + ROOM_NO + r")\b", re.I)
_NUM = re.compile(r"(?<![\w.'\"/-])(" + ROOM_NO + r")(?![\w'\"/]|-\d)", re.I)


def levels_named(text: str) -> list[str]:
    """The record level ids a message names ("second-floor" → L2, "level 1" → L1, "basement" → B1)."""
    out = []
    for m in _LEVEL.finditer(text or ""):
        word = (m.group(1) or m.group(2) or "").lower()
        if m.group(3):
            lv = "B1"
        elif m.group(4):
            lv = "L2" if re.search(r"up", m.group(4), re.I) else "L1"
        else:
            n = _ORD.get(word) or (int(word) if word.isdigit() else None)
            lv = f"L{n}" if n else None
        if lv and lv not in out:
            out.append(lv)
    return out


def _split(num: str) -> tuple[str, int, str] | None:
    m = re.fullmatch(r"([A-Z]*)-?(\d+)([A-Z]{0,2})", str(num or "").upper().replace(" ", ""))
    if not m:
        return None
    return m.group(1), int(m.group(2)), m.group(3)


def expand_range(a: str, b: str, keys: list[str]) -> list[str]:
    """The record keys between two printed numbers (inclusive), same prefix: A104-A107 → A104, A105, A106, A107; 101 to
    105 → whatever of 101..105 the record holds (suffixed keys like 105A included)."""
    sa, sb = _split(a), _split(b)
    if not sa or not sb:
        return []
    pre = sa[0] or sb[0]
    if sa[0] and sb[0] and sa[0] != sb[0]:
        return []
    lo, hi = sorted((sa[1], sb[1]))
    if hi - lo > 200:
        return []
    out = []
    for k in keys:
        sk = _split(k)
        if sk and sk[0] == pre and lo <= sk[1] <= hi:
            out.append(k)
    return sorted(out, key=lambda k: (_split(k)[1], k))


def room_numbers(text: str) -> list[str]:
    """Room-number-shaped tokens in a message (A206, 110, B-12), ranges left as their two ends."""
    return [m.group(1).upper() for m in _NUM.finditer(text or "") if re.search(r"\d", m.group(1))]


def _name_words(e) -> str:
    return printed(e["facts"].get("name") or "")


def _plain(text: str) -> str:
    """Apostrophes dropped, so "womens toilet" names WOMEN'S TOILET."""
    return re.sub(r"['\u2019`]", "", str(text or ""))


def _names_contain(room_name: str, name: str) -> bool:
    """The room's printed name is ``name`` or holds it as whole words."""
    if room_name == name:
        return True
    a, b = _plain(room_name).upper(), _plain(name).upper()
    return bool(b) and re.search(r"(?<![A-Z0-9])" + re.escape(b) + r"(?![A-Z0-9])", a) is not None


def _in_group(e, group: str) -> bool:
    name = _name_words(e)
    # "W.TLT." is W and TLT; "J.C." stays J.C. too
    toks = set(re.findall(r"[A-Z.]+", name)) | set(re.findall(r"[A-Z]+", name)) | {name}
    return any(n in toks or (" " in n and n in name) for n in GROUPS.get(group, ()))


def resolve_rooms(rooms: list[dict], query: str) -> dict:
    """{"rooms": [entities], "how": exact | range | list | name | group | all, "group": bool, "levels": [...],
    "candidates": [labels]} for what ``query`` names. A group ("second-floor offices") is every room of that kind on
    those levels; a single name that several rooms share ("the office") is ambiguous, with them as candidates."""
    q = " ".join(str(query or "").split())
    levels = levels_named(q)
    by_key = {canonical(e["key"].split("@")[0]): e for e in rooms}
    keys = list(by_key)

    def on_level(e):
        if not levels:
            return True
        lv = e["facts"].get("levels") or ([e["facts"]["level"]] if e["facts"].get("level") else [])
        return bool(set(lv) & set(levels))

    out = {"rooms": [], "how": "", "group": False, "levels": levels, "candidates": []}
    picked = []
    for m in _RANGE.finditer(q):
        got = expand_range(m.group(1), m.group(2), keys)
        if got:
            picked += [by_key[k] for k in got if by_key[k] not in picked]
            out["how"] = "range"
    rest = _RANGE.sub(" ", q)
    for n in room_numbers(rest):
        e = by_key.get(canonical(n))
        if e is None and re.fullmatch(r"\d{2,4}[A-Z]?", n):
            # a bare number on a set that prefixes its rooms (206 → A206): only when one room matches
            hits = [x for k, x in by_key.items() if re.fullmatch(r"[A-Z]{1,3}" + re.escape(n), k)]
            e = hits[0] if len(hits) == 1 else None
        if e is not None and e not in picked:
            picked.append(e)
            out["how"] = out["how"] or "exact"
        elif e is None:
            # the rooms numbered like it: same prefix, same leading digit (A299 → the A2xx rooms)
            sn = _split(n)
            out["candidates"] += [x["label"] for k, x in by_key.items() if sn and _split(k) and _split(k)[0] == sn[0]
                                  and str(_split(k)[1])[:1] == str(sn[1])[:1]][:8]
    if picked:
        out["rooms"] = picked
        out["group"] = len(picked) > 1
        if len(picked) > 1 and out["how"] == "exact":
            out["how"] = "list"
        return out
    low = q.lower()
    if _ALL_ROOMS.search(q):
        out.update(rooms=[e for e in rooms if on_level(e)], how="all", group=True)
        return out
    # a room name printed on this set ("break room", "boardroom", "main operations"), longest first
    names = sorted({_name_words(e) for e in rooms if len(_name_words(e)) >= 3}, key=len, reverse=True)
    plural = _PLURAL_GROUP.search(low)
    # every room name and room kind the message names ("the classrooms and offices"), longest first, each span once
    taken, hits, how, singular_only = low, [], "", True
    taken = _plain(taken)
    for name in names:
        rx = r"(?<![\w])" + re.escape(_plain(name.lower())) + r"(?:s|es)?(?![\w])"
        m = re.search(rx, taken)
        if not m:
            continue
        # the rooms printed with that name, and those whose printed name holds it as whole words ("toilet rooms":
        # TOILET and MEN'S TOILET; "storage": STORAGE and BALL STORAGE)
        got = [e for e in rooms if _names_contain(_name_words(e), name) and on_level(e)]
        if m.group(0).endswith("s") or re.match(r"\s+rooms\b", taken[m.end():]):
            # a printed name that is a kind of room, asked in the plural ("toilet rooms", "toilets"): every room of that
            # kind (TOILET, MEN'S TOILET and W.TLT.)
            for group, names_of in GROUPS.items():
                if name in names_of:
                    got += [e for e in rooms if _in_group(e, group) and on_level(e) and e not in got]
        if not got:
            out["candidates"] += [e["label"] for e in rooms if _names_contain(_name_words(e), name)][:12]
            continue
        singular_only = singular_only and not m.group(0).endswith("s")
        taken = taken[:m.start()] + " " * (m.end() - m.start()) + taken[m.end():]
        hits += [e for e in got if e not in hits]
        how = how or "name"
    for word, group in sorted(_GROUP_WORDS.items(), key=lambda kv: -len(kv[0])):
        m = re.search(r"\b" + re.escape(word) + r"\b", taken)
        if not m:
            continue
        got = [e for e in rooms if _in_group(e, group) and on_level(e)]
        taken = taken[:m.start()] + " " * (m.end() - m.start()) + taken[m.end():]
        if got:
            singular_only = singular_only and not word.endswith("s") and group != "restroom"
            hits += [e for e in got if e not in hits]
            how = how or "group"
        else:
            out["candidates"] += [e["label"] for e in rooms if _in_group(e, group)][:12]
    if hits:
        # "the office" with 9 offices: ambiguous unless the person said offices (plural), a level, or a room kind
        out.update(rooms=hits, how=how, group=len(hits) > 1,
                   ambiguous=len(hits) > 1 and singular_only and not plural and not levels)
        return out
    if not out["candidates"]:
        words = [w for w in re.findall(r"[A-Z]{3,}", q.upper()) if w not in ("THE", "ROOM", "ROOMS", "WHAT", "WHICH")]
        out["candidates"] = [e["label"] for e in rooms if any(w in _name_words(e) for w in words)][:12]
    return out


# ── doors ───────────────────────────────────────────────────────────────────

DOOR_NO = r"[A-Z]{0,3}-?\d{1,4}[A-Z]{0,2}(?:-\d+)?"
_DOOR_RANGE = re.compile(r"\b(" + DOOR_NO + r")\s*(?:-|–|—|to|thru|through)\s*(" + DOOR_NO + r")\b", re.I)


def resolve_doors(openings: list[dict], query: str) -> dict:
    q = " ".join(str(query or "").split())
    by_key = {canonical(e["key"].split("@")[0]): e for e in openings}
    out = {"doors": [], "how": "", "candidates": []}
    q2 = re.sub(r"^\s*(?:doors?|drs?\.?)\s*(?:no\.?|#)?\s*", "", q, flags=re.I)
    k = canonical(q2)
    if k in by_key:
        return {**out, "doors": [by_key[k]], "how": "exact"}
    for m in _DOOR_RANGE.finditer(q):
        if canonical(m.group(0)) in by_key:        # a mark printed with a dash (A218-1) is one door
            continue
        got = expand_range(m.group(1), m.group(2), list(by_key))
        out["doors"] += [by_key[x] for x in got if by_key[x] not in out["doors"]]
        out["how"] = "range" if got else out["how"]
    rest = _DOOR_RANGE.sub(" ", q) if out["doors"] else q
    for m in re.finditer(r"(?<![\w-])(" + DOOR_NO + r")(?![\w])", rest, re.I):
        tok = canonical(m.group(1))
        if not re.search(r"\d", tok):
            continue
        e = by_key.get(tok)
        if e is None and re.fullmatch(r"\d{2,4}[A-Z]{0,2}", tok):
            hits = [x for kk, x in by_key.items() if re.fullmatch(r"[A-Z]{1,3}" + re.escape(tok), kk)]
            e = hits[0] if len(hits) == 1 else None
        if e is not None and e not in out["doors"]:
            out["doors"].append(e)
            out["how"] = out["how"] or "exact"
        elif e is None:
            out["candidates"] += [x["label"] for kk, x in by_key.items() if kk.startswith(tok[:3])][:6]
    if len(out["doors"]) > 1 and out["how"] == "exact":
        out["how"] = "list"
    return out


# ── codes ───────────────────────────────────────────────────────────────────

def code_key(text: str) -> str:
    """CPT1 / CPT-1 / cpt 1 / "CPT - 1" → CPT1 (the record's canonical key)."""
    return canonical(text)


def _letters_rest(key: str) -> tuple[str, str]:
    m = re.match(r"^([A-Z]*)(.*)$", key)
    return (m.group(1), m.group(2)) if m else (key, "")


def _one_edit(a: str, b: str) -> str | None:
    """'transposed' / 'one letter added' / 'one letter changed' when a and b are one edit apart, else None."""
    if a == b:
        return None
    if len(a) == len(b):
        diff = [i for i in range(len(a)) if a[i] != b[i]]
        if len(diff) == 2 and diff[1] == diff[0] + 1 and a[diff[0]] == b[diff[1]] and a[diff[1]] == b[diff[0]]:
            return "letters transposed" if len(a) >= 3 else None
        if len(diff) == 1 and len(a) >= 3:
            return "one letter different"
        return None
    if abs(len(a) - len(b)) == 1:
        s, t = (a, b) if len(a) < len(b) else (b, a)
        if len(s) < 2:
            return None
        for i in range(len(t)):
            if t[:i] + t[i + 1:] == s:
                return "one letter more or less"
    return None


def near_key(a: str, b: str) -> str | None:
    """Two codes that are one letter apart in their letter part with the same number (PTF-2 / PFT-2, PBT-1 / PTB-1,
    PT-1 / PTL-1): the way a typo looks. Different numbers (CPT-1 / CPT-2) are different codes, never near."""
    la, ra = _letters_rest(canonical(a))
    lb, rb = _letters_rest(canonical(b))
    if ra != rb or not ra or not la or not lb:
        return None
    return _one_edit(la, lb)


# ── item types → schedules ──────────────────────────────────────────────────

# what a person asks about (an item type) → how a schedule of it is titled, headed and typed, on every set and
# discipline. Most specific first: "toilet partitions" before "partitions", "overhead doors" before any door words.
# (name, ask, title, header, kinds, row): a schedule fits by its title or a header; by its kind alone only when no
# schedule's title or header fits; `row` finds the rows of a broader schedule that are this item (an overhead door in
# the door schedule), so the answer is those rows, never the whole schedule.
def _i(pattern):
    return re.compile(pattern, re.I)


ITEM_TYPES = (
    ("overhead door", _i(r"\b(?:overhead|coiling|roll(?:ing|[- ]?up)|sectional|garage|bay|apparatus(?:\s+bay)?)\s+(?:service\s+)?"
                         r"(?:doors?|grilles?|shutters?|openings?)\b|\boverhead\s+doors?\b|\bo\.?h\.?\s*doors?\b|\bOHDs?\b"),
     _i(r"OVERHEAD|COILING|ROLLING DOOR|ROLL-?UP|SECTIONAL DOOR|GARAGE DOOR"), None, (),
     _i(r"\bOVERHEAD\b|\bCOILING\b|\bROLL(?:ING|[- ]?UP)\b|\bSECTIONAL\b|\bGARAGE\b")),
    ("lintel", _i(r"\blintels?\b|\bloose\s+angles?\b"), _i(r"LINTEL"), _i(r"\bLINTEL"), (), None),
    ("louver", _i(r"\blouvers?\b|\blouvres?\b"), _i(r"LOUVER|LOUVRE"), _i(r"\bLOUVER"), (), None),
    ("toilet partition", _i(r"\b(?:toilet|restroom|bathroom|urinal|shower)\s+(?:partitions?|compartments?|stalls?|screens?)\b|"
                            r"\bcompartments?\b|\bprivacy\s+screens?\b"),
     _i(r"TOILET PARTITION|TOILET COMPARTMENT|COMPARTMENT|URINAL SCREEN"), _i(r"\bCOMPARTMENT|\bPARTITION (?:TYPE|MAT|MOUNT)"),
     ("specialties",), None),
    ("toilet accessory", _i(r"\b(?:toilet|restroom|bath(?:room)?|washroom)\s+accessor(?:y|ies)\b|\baccessor(?:y|ies)\b|\bgrab\s+bars?\b|"
                            r"\bsoap\s+dispensers?\b|\bpaper\s+towel\s+\w+|\bhand\s+dryers?\b|\btoilet\s+(?:paper|tissue)\s+\w+|"
                            r"\bnapkin\s+\w+"),
     _i(r"ACCESSOR"), None, ("toilet_accessory",), None),
    ("partition type", _i(r"\bpartition\s+types?\b|\bwall\s+types?\b|\bpartitions?\b|\bstud\s+walls?\b"),
     _i(r"PARTITION TYPE|WALL TYPE|PARTITION SCHEDULE|WALL SCHEDULE|PARTITION LEGEND|WALL LEGEND"), None, ("wall_type",), None),
    ("countertop", _i(r"\bcounter\s*-?\s*tops?\b|\bvanity\s+tops?\b|\bcounters\b"), _i(r"COUNTER ?TOP|VANIT"),
     _i(r"COUNTER ?TOP"), (), None),
    ("locker", _i(r"\blockers?\b(?!\s+rooms?)"), _i(r"\bLOCKERS?\b(?! ROOM)"), _i(r"\bLOCKER\b"), (), None),
    ("signage", _i(r"\bsign(?:s|age)\b|\bsign\s+types?\b"), _i(r"\bSIGN"), None, ("signage",), None),
    ("casework", _i(r"\bcasework\b|\bmillwork\b|\bcabinets?\b|\bcabinetry\b"), _i(r"CASEWORK|MILLWORK|CABINET"),
     _i(r"\bCABINET|\bCASEWORK"), ("casework",), None),
    ("fire extinguisher", _i(r"\bfire\s+extinguishers?\b|\bextinguisher\s+cabinets?\b"), _i(r"EXTINGUISHER"), None, (), None),
    ("footing", _i(r"\bfootings?\b|\bftgs?\b"), _i(r"FOOTING|\bFTG"), _i(r"\bFOOTING|\bFTG\b"), (), None),
    ("pier", _i(r"\bpiers?\b|\bcaissons?\b|\bpiles?\b|\bdrilled\s+shafts?\b"), _i(r"\bPIERS?\b|CAISSON|\bPILES?\b|DRILLED SHAFT"),
     None, (), None),
    ("column", _i(r"\b(?:steel|concrete|structural|wood|cmu|masonry|hss|pipe|tube)\s+columns?\b|\bcolumns?\s+(?:schedule|sizes?|types?|marks?|base\s+plates?)\b|\bcolumns?\s+[A-Z]{0,2}-?\d"),
     _i(r"COLUMN"), None, (), None),
    ("beam", _i(r"\bbeams?\b|\bgirders?\b|\b(?:structural|door|window|opening|steel|wood|lvl)\s+headers?\b|\bheaders?\s+(?:over|above|at|for)\b"),
     _i(r"\bBEAMS?\b|GIRDER|\bHEADERS?\b"), None, (), None),
    ("joist", _i(r"\bjoists?\b"), _i(r"JOIST"), None, (), None),
    ("shear wall", _i(r"\bshear\s+walls?\b|\bhold[- ]?downs?\b"), _i(r"SHEAR WALL|HOLD-?DOWN"), None, (), None),
    ("water heater", _i(r"\bwater\s+heaters?\b"), _i(r"WATER HEATER"), None, (), None),
    # items a set details rather than schedules: their details' titles and callouts answer them
    ("threshold", _i(r"\bthresholds?\b|\bsaddles?\b|\btransition\s+strips?\b|\bfloor\s+transitions?\b"),
     _i(r"THRESHOLD|SADDLE|TRANSITION"), None, (), _i(r"\bTHRESHOLD|\bSADDLE")),
    # civil / site tables (read from aligned text on civil sheets when no grid was read): pipes, structures, paving
    ("site structure", _i(r"\b(?:manholes?|catch\s+basins?|curb\s+inlets?|area\s+drains?|drainage\s+structures?|"
                          r"storm\s+structures?|sanitary\s+structures?|junction\s+box(?:es)?|cleanouts?|"
                          r"structures?\s+(?:table|schedule|data)|rim\s+(?:elevations?|elevs?)|inverts?)\b"),
     _i(r"STRUCTURE|MANHOLE|CATCH BASIN|INLET"), _i(r"^\s*RIM\b|\bGRATE\b|^\s*STRUCT"), ("site",), None),
    ("site pipe", _i(r"\b(?:storm|sanitary|sewer|water|utility|underground|site)\s+(?:drain(?:age)?\s+|sewer\s+|service\s+|main\s+)?"
                     r"(?:pipes?|piping|lines?|runs?|data|table|schedule)\b|\bstorm\s+(?:drains?|sewers?)\b|"
                     r"\bsanitary\s+sewers?\b|\bculverts?\b|\bpipe\s+(?:table|data|schedule|slopes?|lengths?)\b"),
     _i(r"STORM\s+(?:DRAIN|SEWER)|SANITARY\s+SEWER|\bPIPE\s+(?:TABLE|DATA|SCHEDULE)|CULVERT|UTILITY\s+(?:TABLE|SCHEDULE)"), _i(r"^\s*SLOPE\b|^\s*INVERT|^\s*INV\b|^\s*DIRECTION\b"), ("site",), None),
    ("paving", _i(r"\bpav(?:ing|ement)\b|\basphalt\b|\bstriping\b"), _i(r"PAVING|PAVEMENT|ASPHALT|STRIPING"),
     _i(r"\bSURFACE COURSE\b|\bBASE COURSE\b|\bSUBBASE\b"), (), None),
)


# what a row of a broader schedule prints when it IS the item ("GB-1 GRAB BAR" in a RESTROOM FIXTURE SCHEDULE)
ITEM_CONTENT = {
    "toilet accessory": _i(r"\bGRAB\s+BARS?\b|\bDISPENSERS?\b|\bNAPKIN\b|\bMIRRORS?\b|\bCOAT\s+HOOKS?\b|\bSOAP\b|"
                           r"\bHAND\s+DRYERS?\b|\bSEAT\s+COVERS?\b|\bTISSUE\b|\bBABY\s+CHANGING|\bWASTE\s+RECEPTACLE"),
    "toilet partition": _i(r"\bTOILET\s+(?:PARTITIONS?|COMPARTMENTS?)\b|\bCOMPARTMENTS?\b|\bURINAL\s+SCREENS?\b|\bPILASTERS?\b"),
    "lintel": _i(r"\bLINTELS?\b"), "louver": _i(r"\bLOUVERS?\b|\bLOUVRES?\b"), "locker": _i(r"\bLOCKERS?\b"),
    "countertop": _i(r"\bCOUNTER\s*TOPS?\b"), "fire extinguisher": _i(r"\bEXTINGUISHERS?\b"),
    "water heater": _i(r"\bWATER\s+HEATERS?\b"),
}


# a section title that specifies the item where the schedule title words are too broad ("RESILIENT BASE AND
# ACCESSORIES" is no toilet accessory section)
ITEM_SPEC_TITLE = {"toilet accessory": _i(r"(?:TOILET|BATH|WASHROOM|RESTROOM)\b.*ACCESSOR"),
                   "toilet partition": _i(r"TOILET\s+(?:COMPARTMENT|PARTITION)|COMPARTMENTS|CUBICLES")}


def item_types(text: str) -> list[str]:
    """The item types a question names, most specific first, each span once ("toilet partitions" is not also
    "partitions")."""
    q = " ".join(str(text or "").split())
    out, spans = [], {}
    for name, ask, *_ in ITEM_TYPES:
        m = ask.search(q)
        if m:
            out.append(name)
            spans[name] = (m.start(), m.end(), m.group(0))
            q = q[:m.start()] + " " * (m.end() - m.start()) + q[m.end():]
    # a container named after what it holds ("fire extinguisher cabinet", "hose cabinet") is that item, never the
    # container's own item type (no casework schedule stands in for a fire extinguisher cabinet)
    for name in list(out):
        s, e, said = spans[name]
        if _CONTAINER.fullmatch(said) and any(n != name and 0 <= s - spans[n][1] <= 2 for n in out):
            out.remove(name)
    return out


_CONTAINER = _i(r"cabinets?|cabinetry|boxe?s?|enclosures?|housings?")


def item_type_of(text: str, sits_in: str = "", heading: str = "") -> str:
    """The item type a printed product or row names: by its own words (a specific item word: HAND DRYER is a toilet
    accessory, FIRE EXTINGUISHER CABINET a fire extinguisher); else by the title of the schedule or legend it is printed
    in; the heading printed above it only last. A bare container word ("CABINET", "DOOR") in its own words decides only
    when nothing it sits in names a more specific item. "" when nothing names one."""
    def named(t):
        got = item_types(t)
        if got:
            return got[0], spans_container(t, got[0])
        for name, rx in ITEM_CONTENT.items():
            if rx.search(str(t or "")):
                return name, False
        return "", False

    def spans_container(t, name):
        ask = item_type(name)[1]
        m = ask.search(" ".join(str(t or "").split()))
        return bool(m and _CONTAINER.fullmatch(m.group(0)))
    own, generic = named(text)
    if own and not generic:
        return own
    for ctx in (sits_in, heading):
        got, ctx_generic = named(ctx)
        if got and (not own or got != own) and not (ctx_generic and own):
            return got
    return own


def item_type(name: str):
    return next((t for t in ITEM_TYPES if t[0] == name), None)


def schedules_for_item(schedules: list[dict], name: str, rows_of=None) -> tuple[list[dict], str, dict]:
    """(schedules, how, rows) for one item type: its title or a header fits ("title"); else rows of a broader schedule
    that are this item ("rows", {schedule id: [row ids]}); else the schedule kind alone ("kind"); else ([], "none", {})."""
    t = item_type(name)
    if t is None:
        return [], "none", {}
    _, _, title_rx, header_rx, kinds, row_rx = t
    # a title printed with dimensions ("10' W X 10' TALL ... COILING OVERHEAD DOOR") is elevation text read as a table
    fit = [s for s in schedules if not re.search(r"\d\s*['\"]", str(s["facts"].get("title") or ""))
           and (title_rx.search(str(s["facts"].get("title") or ""))
                or (header_rx is not None and s["facts"].get("kind") != "reference_table"
                    and any(header_rx.search(str(h or "")) for h in s["facts"].get("headers") or [])))]
    if fit:
        return fit, "title", {}
    if row_rx is not None and rows_of is not None:
        rows = {}
        for s in schedules:
            if s["facts"].get("kind") not in ("door", "window", "equipment", "specialties"):
                continue
            hit = [rid for rid, cells in rows_of(s) if any(row_rx.search(str(v or "")) for v in cells.values())]
            if hit:
                rows[s["id"]] = hit
        if rows:
            return [s for s in schedules if s["id"] in rows], "rows", rows
    content = ITEM_CONTENT.get(name)
    if content is not None and rows_of is not None:
        rows = {}
        for s in schedules:
            if s["facts"].get("kind") in ("title_block", "non_schedule", "sheet_index", "revisions", "keynotes", "panel",
                                          "reference_table", "room_schedule"):
                continue
            got = rows_of(s)
            hit = [rid for rid, cells in got if any(content.search(str(v or "")) for v in cells.values())]
            if len(hit) >= 2 or (hit and len(hit) == len(got)):
                rows[s["id"]] = hit
        if rows:
            return [s for s in schedules if s["id"] in rows], "rows", rows
    by_kind = [s for s in schedules if s["facts"].get("kind") in kinds]
    if by_kind:
        return by_kind, "kind", {}
    return [], "none", {}
