"""Unit finish plans: a hotel or apartment set gives each unit TYPE its finishes on its own finish plan sheet.

Live 2026-11-05 (hotel guest floors): the floor plans of floors 2 and 3 print only the unit type in each unit ("KSS",
"QQSS", "EXT. KSS", "H.C. QQSS", "QQSS-C"), no room numbers and no room finish schedule. Each unit type has its own
enlarged finish plan sheet ("KING STUDIO / FINISH PLAN", "QQS ACC / FINISH PLAN") whose floor is tagged with a floor /
base stack ("RF 01G" over "B 01G"; the accessible unit's bath "T 01G" with "B 02G"). The floor takeoff traced 236 rooms
and left every one UNASSIGNED FLOOR, so nothing priced.

Read deterministically from the pages' own text layer (no model call):

  unit plans   a page with a view title ending FINISH PLAN whose title names a unit type (the title words on the
               FINISH PLAN line and the line above it, in that view title's column); its floor finishes are the code
               stacks on the page: a base code (B, RB, WB, VB, TB, CB, WDB...) with another code right above or below
               it. The unit's floor is the code most of its stacks carry (a tie goes to the code most unit plans carry:
               the accessible unit's bath tile does not make the whole unit tile); the other floor codes are listed.
  unit labels  a word on the floor plan that names a unit type: the type's initials ("KSS" for KING STUDIO [SUITE]),
               one of its title words ("QQS"), or that with one more letter ("QQSS" for "QQS"); a trailing "-C"
               (connecting) is part of the label; "H.C." / "ACC" and "EXT." printed with it (just above, overlapping
               it) are its modifiers.
  rooms        a floor-model room holding exactly one unit type's labels takes that type's floor and base. The plan
               whose title carries the same modifiers wins (KSS + H.C. -> the KSS ACC plan); a type with no plan of its
               modifiers takes its plain plan. Two unit types in one room: neither (the chat sorts it out).

Page fractions throughout (the visual frame native_words gives).

    unit_plans(pages: {page_key: words}) -> [{key, title, core, mods, floor, base, others}]
    unit_labels(words) -> [{core, mods, x, y, text}]
    match(label, plans) -> plan | None
    room_units(rooms: {id: polygon}, words, plans) -> {id: {code, base, unit, plan, others}} | {id: {conflict: [...]}}
"""
from __future__ import annotations

import re
from collections import Counter

PAIR_CODE = re.compile(r"^[A-Z]{1,4}$")                  # "RF" in "RF 01G": a code printed as letters + number words
PAIR_NUM = re.compile(r"^\d{1,3}[A-Z]?$")
ONE_CODE = re.compile(r"^([A-Z]{1,4})-?(\d{1,3}[A-Z]?)$")  # "RB1", "CPT-1", "B01G"
BASE_PREFIX = {"B", "RB", "WB", "VB", "TB", "CB", "WDB", "PTB", "RBS", "SB", "BS", "BT", "CBS", "MB"}
NOT_FLOOR_PREFIX = {"P", "PT", "PNT", "PL", "M", "WC", "WD", "ACT", "GWB", "GYP", "CG", "SS", "MR", "FB", "EP", "RC", "J",
                    "D", "W", "SCB", "DF"}
ACCESSIBLE = re.compile(r"^(?:H\.?C\.?|ACC\.?|ACCESSIBLE|ADA|ACCESS\.?)$")
EXTENDED = re.compile(r"^(?:EXT\.?|EX\.?|EXTENDED)$")
CONNECTING = re.compile(r"^(?:CONN\.?|CONNECTING)$")
TITLE_STOP = {"FINISH", "PLAN", "PLANS", "FLOOR", "ENLARGED", "UNIT", "TYPE", "TYP", "TYP.", "GUEST", "ROOM", "GUESTROOM",
              "AND", "&", "-", "SUITE", "SUITES"}
LABEL = re.compile(r"^([A-Z]{2,6})(-C)?$")              # "KSS", "QQSS-C"; a room or door number is never a label
STACK_GAP = 2.2            # a floor and its base code: this many letter heights apart at most, one above the other
LINE_GAP = 1.8             # the title line above FINISH PLAN: within this many letter heights
TITLE_COLUMN = 0.02        # ...and starting within this page fraction of the FINISH word's left edge
MOD_REACH = 1.6            # a modifier (H.C., EXT.) just above or below its label: this many letter heights


def _c(w):
    b = w["bbox"]
    return (b[0] + b[2]) / 2, (b[1] + b[3]) / 2, max(1e-6, b[3] - b[1])


def _up(words) -> list:
    return [(str(w.get("text") or "").strip().upper(), w) for w in words or [] if len(w.get("bbox") or []) == 4
            and str(w.get("text") or "").strip()]


def codes_on(words) -> list:
    """Finish codes printed on a page: {code, prefix, x, y, h}. A code is one word ("RB1", "CPT-1") or a letters word
    with its number word right after it on the same line ("RF" "01G")."""
    up = _up(words)
    out, used = [], set()
    for i, (t, w) in enumerate(up):
        x, y, h = _c(w)
        m = ONE_CODE.match(t)
        if m:
            out.append({"code": f"{m.group(1)}{m.group(2)}", "prefix": m.group(1), "x": x, "y": y, "h": h})
            continue
        if not PAIR_CODE.match(t):
            continue
        b = w["bbox"]
        nxt = [(j, v) for j, (u, v) in enumerate(up) if j != i and j not in used and PAIR_NUM.match(u)
               and abs(_c(v)[1] - y) <= 0.5 * h and 0 <= v["bbox"][0] - b[2] <= 1.2 * h]
        if not nxt:
            continue
        j, v = min(nxt, key=lambda q: q[1]["bbox"][0])
        used.add(j)
        out.append({"code": f"{t}{up[j][0]}", "prefix": t, "x": (b[0] + v["bbox"][2]) / 2, "y": y, "h": h})
    return out


def stacks(codes: list) -> list:
    """(floor code, base code) pairs: a base code with a non-base, non-wall code right above or below it."""
    out = []
    bases = [c for c in codes if c["prefix"] in BASE_PREFIX]
    for b in bases:
        near = [c for c in codes if c is not b and c["prefix"] not in BASE_PREFIX and c["prefix"] not in NOT_FLOOR_PREFIX
                and abs(c["x"] - b["x"]) <= 2.5 * b["h"] and 0 < abs(c["y"] - b["y"]) <= STACK_GAP * b["h"]]
        if near:
            f = min(near, key=lambda c: abs(c["y"] - b["y"]))
            out.append((f["code"], b["code"]))
    return out


def _initials(words: list[str]) -> str:
    return "".join(w[0] for w in words if w and w[0].isalpha())


def _title_words(words, finish_w) -> list[str]:
    """The view title's words: those on the FINISH PLAN line before FINISH, then the line just above it in its column."""
    fx, fy, h = _c(finish_w)
    x0 = finish_w["bbox"][0]
    out_same = [(v["bbox"][0], t) for t, v in _up(words) if abs(_c(v)[1] - fy) <= 0.5 * h and x0 - 0.12 <= v["bbox"][0] < x0]
    above = [(v["bbox"][0], t) for t, v in _up(words) if 0.5 * h < fy - _c(v)[1] <= LINE_GAP * h
             and abs(_c(v)[2] - h) <= 0.25 * h and x0 - TITLE_COLUMN <= v["bbox"][0] <= x0 + 0.12]
    # the line above starts in FINISH's column: drop words of a neighbouring view title further right
    above.sort()
    kept, last = [], None
    for x, t in above:
        if last is not None and x - last > 0.06:
            break
        kept.append(t)
        last = x
    same = [t for _x, t in sorted(out_same)]
    # a title written after the words FINISH PLAN on the same line ("FINISH PLAN QQS") is the line's own words
    return kept + same


def _plan_title(words) -> list[list[str]]:
    """Each FINISH PLAN view title on the page, as its words (the words FINISH and PLAN left out)."""
    up = _up(words)
    titles = []
    for t, w in up:
        if t != "FINISH":
            continue
        x, y, h = _c(w)
        plan = [v for u, v in up if u in ("PLAN", "PLANS") and abs(_c(v)[1] - y) <= 0.5 * h and 0 <= v["bbox"][0] - w["bbox"][2] <= 1.5 * h]
        if not plan:
            continue
        after = sorted((v["bbox"][0], u) for u, v in up if abs(_c(v)[1] - y) <= 0.5 * h
                       and 0 < v["bbox"][0] - plan[0]["bbox"][2] <= 0.06)
        words_ = _title_words(words, w) + [u for _x, u in after]
        titles.append(words_)
    return titles


def _core_and_mods(title: list[str]) -> tuple[list[str], set]:
    mods, core = set(), []
    for t in title:
        if ACCESSIBLE.match(t):
            mods.add("acc")
        elif EXTENDED.match(t):
            mods.add("ext")
        elif CONNECTING.match(t):
            mods.add("conn")
        elif t not in TITLE_STOP and re.fullmatch(r"[A-Z]{2,}", t):
            core.append(t)
    return core, mods


def unit_plans(pages: dict) -> list[dict]:
    """[{key, title, core, abbrevs, mods, floor, base, others}] for every unit-type finish plan in ``pages``
    ({page key: words}). A page whose title names no type (a whole-floor finish plan) or has no floor/base stack is
    not one."""
    out = []
    for key, words in pages.items():
        titles = _plan_title(words)
        if len(titles) != 1:
            continue             # a sheet of several finish plans keys rooms, not one unit type
        core, mods = _core_and_mods(titles[0])
        if not core or any(w in ("FIRST", "SECOND", "THIRD", "FOURTH", "FIFTH", "LEVEL", "BUILDING") for w in titles[0]):
            continue
        pairs = stacks(codes_on(words))
        if not pairs:
            continue
        floors = Counter(f for f, _b in pairs)
        bases: dict = {}
        for f, b in pairs:
            bases.setdefault(f, Counter())[b] += 1
        abbrevs = {w for w in core if len(w) >= 2} | ({_initials(core)} if len(core) >= 2 else set())
        out.append({"key": key, "title": " ".join(titles[0]), "core": core, "abbrevs": abbrevs, "mods": mods,
                    "floors": floors, "bases": bases})
    every = Counter()
    for p in out:
        every.update(set(p["floors"]))
    for p in out:
        top = max(p["floors"].values())
        best = sorted((f for f, n in p["floors"].items() if n == top), key=lambda f: (-every[f], f))[0]
        p["floor"] = best
        p["base"] = p["bases"][best].most_common(1)[0][0]
        p["others"] = sorted(f for f in p["floors"] if f != best)
    return out


def _abbrev_fits(label: str, abbrev: str) -> bool:
    return label == abbrev or (len(abbrev) >= 2 and label.startswith(abbrev) and len(label) - len(abbrev) == 1
                               and label[-1] == "S")


def unit_labels(words, plans: list[dict]) -> list[dict]:
    """The unit-type labels printed on a floor plan: [{core, mods, x, y, text}]. Only words some unit plan's title
    abbreviates are labels; the H.C. / EXT. word printed right above or below a label is its modifier."""
    up = _up(words)
    abbrevs = {a for p in plans for a in p["abbrevs"]}
    out = []
    for t, w in up:
        m = LABEL.match(t)
        if not m or not any(_abbrev_fits(m.group(1), a) for a in abbrevs):
            continue
        x, y, h = _c(w)
        mods = {"conn"} if m.group(2) else set()
        for u, v in up:
            vx, vy, _vh = _c(v)
            if v is w or abs(vy - y) > MOD_REACH * h or abs(vy - y) < 0.4 * h:
                continue
            if v["bbox"][0] > w["bbox"][2] or v["bbox"][2] < w["bbox"][0]:
                continue        # not over the label
            if ACCESSIBLE.match(u):
                mods.add("acc")
            elif EXTENDED.match(u):
                mods.add("ext")
        out.append({"core": m.group(1), "mods": mods, "x": x, "y": y, "text": t})
    return out


def match(label: dict, plans: list[dict]) -> dict | None:
    """The unit plan for one label: its type's plans, the one whose modifiers agree best (accessible counts most)."""
    mine = [p for p in plans if any(_abbrev_fits(label["core"], a) for a in p["abbrevs"])]
    if not mine:
        return None

    def score(p):
        return (("acc" in p["mods"]) == ("acc" in label["mods"]),
                ("ext" in p["mods"]) == ("ext" in label["mods"]),
                ("conn" in p["mods"]) == ("conn" in label["mods"]),
                -len(p["mods"]))
    mine.sort(key=score, reverse=True)
    if ("acc" in mine[0]["mods"]) != ("acc" in label["mods"]) and "acc" in label["mods"]:
        # no accessible plan of this type: the plain plan's floor still holds, its bath may differ
        pass
    return mine[0]


def room_units(rooms: dict, words, plans: list[dict]) -> dict:
    """{room id: {code, base, unit, plan, others}} for the rooms holding one unit type's labels; {room id: {conflict}}
    when a room holds labels of types with different floors."""
    from shapely.geometry import Point
    if not plans:
        return {}
    labels = unit_labels(words, plans)
    out = {}
    for rid, poly in rooms.items():
        if poly is None or poly.is_empty:
            continue
        hits = []
        for lab in labels:
            if poly.contains(Point(lab["x"], lab["y"])):
                p = match(lab, plans)
                if p is not None:
                    hits.append((lab, p))
        if not hits:
            continue
        floors = {p["floor"] for _l, p in hits}
        if len(floors) > 1:
            out[rid] = {"conflict": sorted(f"{lab['text']}: {p['floor']}" for lab, p in hits)}
            continue
        lab, p = hits[0]
        unit = " ".join([*(m.upper() for m in sorted(lab["mods"] - {"conn"})), lab["text"]])
        out[rid] = {"code": p["floor"], "base": p["base"], "unit": unit, "plan": p["key"], "title": p["title"],
                    "others": p["others"]}
    return out
