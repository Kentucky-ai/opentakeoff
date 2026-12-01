"""Counts the drawings state in their callout text (2026-10-28): "how many new sanitary manholes" is answered from the
callouts that name the item, before any tag count or symbol counter.

Civil, plumbing and electrical sheets often print one callout per instance ("STA. 100+41.34 / INSTALL 1 - SANITARY
MANHOLE / RIM = 929.59") or a stated quantity ("(2) NEW SANITARY MANHOLES", "CLEANOUT - 2 EA", "TYP OF 4") instead of a
tag. Each printed line naming the item is read with the line above it and the lines under it (the index's own links):

- its quantity: "(2)", "2 -", "2 EA", "QTY 2", "TYP OF 4", "TWO NEW" (a dimension such as 4'-0" or 48 IN is never one);
- its status, from the words that govern the item (the nearest before it): NEW / PROPOSED / INSTALL / PROVIDE /
  CONSTRUCT → new; EXISTING / EX. / (E) / TAP / CONNECT TO / ADJUST → existing; REMOVE / ABANDON → removed;
  RELOCATE → relocated ("TAP EXISTING SANITARY MANHOLE" is an existing manhole, never a new one);
- its location: a station (STA 100+41.34, with an offset), a label (MH-3, SMH #2), a rim elevation, else its place on
  the sheet.

Lines inside the record's schedule rows and legend entries, legend runs ("EXISTING SANITARY MANHOLE / PROPOSED SANITARY
MANHOLE"), detail titles, abbreviation lists and sentences (general notes) are not callouts. Instances are deduped by
station, label or rim across sheets (a plan and its profile print the same manhole twice). A word of the question the
callout does not print ("storm" for "INSTALL 1 - MANHOLE") leaves the instance unconfirmed, listed apart; a callout naming
another kind ("SANITARY MANHOLE" for storm manholes) is not counted. Deterministic, bounded, never inferred.

callout_counts(v, project_dir, query, sheet_ids=None, allow_bare=False) → {} | {"item", "status_asked", "total",
    "by_status", "instances", "unconfirmed", "stated", "sheets_read", "how"}
"""
from __future__ import annotations

import re
import time
from pathlib import Path

from . import concepts

TIME_BUDGET_S = 5.0
MAX_PAGES = 3000
MAX_INSTANCES = 60

_LEAD = re.compile(r"^\s*(?:(?:please\s+)?(?:can|could)\s+you\s+)?(?:tell\s+me\s+)?(?:how\s+many|the\s+number\s+of|number\s+of|"
                   r"count(?:\s+of)?|tally|total\s+(?:number|count)\s+of|total)\s+(?:the\s+|all\s+(?:the\s+)?|of\s+the\s+)?", re.I)
_END = re.compile(r"\s+(?:are|is|on|in|at|shown|drawn|shall|will|would|do|does|did|to\s+be|per|for|within|along|"
                  r"throughout|required|needed|called|noted|indicated|there|we|i|you|they|go|get|being|have|has|"
                  r"from|across|by|over|under|between|of\s+(?:sheet|drawing|page))\b|[?,;.!]", re.I)
_STATUS_ASK = (("new", re.compile(r"\b(?:new|proposed|added|additional)\b", re.I)),
               ("existing", re.compile(r"\b(?:existing|exist\.?|ex\.)(?!\s+to\s+be\s+removed)", re.I)),
               ("removed", re.compile(r"\b(?:removed|to\s+be\s+removed|demolished|abandoned|demo)\b", re.I)),
               ("relocated", re.compile(r"\brelocated?\b", re.I)))
_ASK_SKIP = {"THE", "A", "AN", "ALL", "OF", "TYPE", "TYPES", "TOTAL", "SHEET", "PLAN", "PLANS", "DRAWING", "DRAWINGS",
             "NEW", "PROPOSED", "ADDED", "ADDITIONAL", "EXISTING", "EXIST", "EX", "REMOVED", "DEMOLISHED", "ABANDONED",
             "RELOCATED", "RELOCATE", "DEMO", "BE", "TO", "AND", "OR", "PLUMBING", "ELECTRICAL", "CIVIL", "MECHANICAL",
             "SITE", "PROJECT", "BUILDING", "ITEM", "ITEMS", "UNIT", "UNITS", "THIS", "THAT", "THESE", "THOSE"}
# the printed short forms of a civil / plumbing modifier word ("SAN" for sanitary)
_MOD_FORMS = {"SANITARY": ("SAN", "SAN.", "SS", "SEWER", "SSMH", "SMH"), "STORM": ("STM", "STM.", "SD", "STMH", "SDMH", "DRAINAGE"),
              "WATER": ("WTR", "W"), "DOMESTIC": ("DOM",), "FIRE": ("FP", "F.P."), "FLOOR": ("FLR",),
              "WALL": ("WCO",), "GRADE": ("GCO",), "ROOF": ("RF",), "DOUBLE": ("DBL", "TWO-WAY", "2-WAY")}

_NUM_WORDS = {"ONE": 1, "TWO": 2, "THREE": 3, "FOUR": 4, "FIVE": 5, "SIX": 6, "SEVEN": 7, "EIGHT": 8, "NINE": 9, "TEN": 10,
              "ELEVEN": 11, "TWELVE": 12}
_UNITS = {"IN", "INCH", "INCHES", "FT", "FEET", "MM", "CM", "M", "LF", "SF", "SY", "CY", "DIA", "DIAM", "DIAMETER", "GAL",
          "GPM", "GPH", "AMP", "AMPS", "A", "V", "VOLT", "W", "WATT", "KW", "KVA", "TON", "TONS", "LB", "LBS", "PSI", "HP",
          "CFM", "MBH", "BTU", "PSF", "DEG", "X"}
_VERB_STATUS = (("new", r"INSTALL(?:ED)?|PROVIDE[DS]?|FURNISH(?:\s+(?:AND|&)\s+INSTALL)?|F\s*&\s*I|CONSTRUCT(?:ED)?|BUILD|ADD|"
                        r"SET|PLACE|REPLACE\s+WITH(?:\s+A)?|NEW"),
                ("existing", r"TAP(?:\s+INTO)?|CONNECT(?:\s+(?:NEW\s+[\w\"'.-]+(?:\s+[\w\"'.-]+){0,3}\s+)?TO)?|TIE\s+(?:IN)?TO|ADJUST|"
                             r"RAISE|LOWER|REBUILD|RECONSTRUCT|PROTECT(?:\s+IN\s+PLACE)?|CORE\s+DRILL|CORE\s+INTO|"
                             r"REHAB(?:ILITATE)?|LINE|EXISTING|EXIST\.?|EX\.?|\(E\)"),
                ("removed", r"REMOVE|DEMOLISH|DEMO|ABANDON|ABANDONED|FILL\s+AND\s+ABANDON|CAP\s+AND\s+ABANDON"),
                ("relocated", r"RELOCATE[D]?"),
                ("new", r"PROPOSED|PROP\.?|\(N\)|\(NEW\)"))
_STATUS_WORDS = {"NEW": "new", "PROPOSED": "new", "PROP": "new", "PROP.": "new", "(N)": "new", "(NEW)": "new",
                 "EXISTING": "existing", "EXIST": "existing", "EXIST.": "existing", "EX": "existing", "EX.": "existing",
                 "(E)": "existing", "(EX)": "existing", "FUTURE": "future", "RELOCATED": "relocated"}
_STATION = re.compile(r"\bSTA(?:TION)?\.?\s*:?\s*(\d{1,4})\s*\+\s*(\d{2}(?:\.\d{1,3})?)(?:\s*,?\s*(\d+(?:\.\d+)?)\s*'?\s*"
                      r"(LT|RT|LEFT|RIGHT)\b\.?)?", re.I)
_RIM = re.compile(r"\bRIM\s*(?:EL\.?|ELEV\.?)?\s*[=:]?\s*(\d{2,5}\.\d{1,3})", re.I)
_SENTENCE = re.compile(r"\b(?:SHALL|SHOULD|MUST|WHERE|UNLESS|REFER\s+TO|IN\s+ACCORDANCE|ACCORDING|COORDINATE|"
                       r"CONTRACTOR|VERIFY|ALL\s+NEW|ALL\s+EXISTING|EACH|EVERY)\b", re.I)
_TITLE = re.compile(r"\bN\.?T\.?S\.?\b|\bNO\s+SCALE\b|\bSCALE\s*:|\bDETAIL\b|\bSECTION\b|\bLEGEND\b|\bSCHEDULE\b|"
                    r"\bABBREVIATIONS?\b|\bSYMBOLS?\b", re.I)
# the line printed under a detail's title
_SCALE_LINE = re.compile(r"^\s*(?:N\.?T\.?S\.?|NOT\s+TO\s+SCALE|NO\s+SCALE|SCALE\s*:.*|\d+/\d+\"?\s*=\s*1'-0\".*)\s*$", re.I)
_QTY_AFTER = re.compile(r"^(?:E?S)?\.?\s*(?:[-–:,]\s*)?(?:\(\s*(\d{1,3})\s*\)(?!\s*[\"'])|(\d{1,3})\s*(?:EA\b\.?|EACH\b|TOTAL\b)|"
                        r"QTY\.?\s*[:=]?\s*(\d{1,3})\b)", re.I)
_TYP_OF = re.compile(r"\bTYP(?:ICAL)?\.?\s*(?:OF\s*)?\(\s*(\d{1,3})\s*\)|\bTYP(?:ICAL)?\.?\s+OF\s+(\d{1,3})\b|"
                     r"\(\s*(\d{1,3})\s*\)\s*TYP(?:ICAL)?\b|\bQTY\.?\s*[:=]?\s*(\d{1,3})\b", re.I)
# a part of the item, not the item: "MANHOLE COVER AND FRAME", "INSTALL 1 - DOWNSPOUT CONNECTION", "CLEANOUT PLUG"
_PART_OF = re.compile(r"^(?:E?S)?\s+(?:CONNECTIONS?|COVERS?|FRAMES?|LIDS?|GRATES?|RINGS?|BOOTS?|ADAPTERS?|STEPS?|CONES?|"
                      r"INVERTS?|STUBS?|CASTINGS?|EXTENSIONS?|SLEEVES?|ADJUSTMENTS?|PLUGS?|CAPS?|BOX(?:ES)?|LEADS?|"
                      r"LATERALS?|COLLARS?|FITTINGS?|BRACKETS?|ARMS?|BASES?|FOUNDATIONS?|PADS?|SCHEDULES?|SUPPORTS?|"
                      r"MOUNTING|HARDWARE|ACCESSOR(?:Y|IES)|ASSEMBLY\s+DETAIL|PROTECTION|DETAILS?)\b", re.I)
_STATUS_AFTER = re.compile(r"^(?:E?S)?\s*\(\s*(NEW|N|EXISTING|EXIST|EX|E|PROPOSED|P)\s*\)", re.I)


def _norm(text) -> str:
    return " ".join(str(text or "").upper().replace("–", "-").replace("—", "-").split())


def _singular(w: str) -> str:
    w = w.upper()
    if len(w) > 4 and w.endswith("IES"):
        return w[:-3] + "Y"
    if len(w) > 4 and w.endswith(("SES", "XES", "CHES", "SHES")):
        return w[:-2]
    if len(w) > 3 and w.endswith("S") and not w.endswith("SS"):
        return w[:-1]
    return w


def _word_rx(word: str) -> str:
    w = re.sub(r"[^A-Z0-9]", "", word.upper())
    if len(w) >= 5:
        return r"(?<![A-Z0-9])" + re.escape(_singular(w)) + r"(?:S|ES)?(?![A-Z0-9])"
    return r"(?<![A-Z0-9])" + re.escape(w) + r"(?:S|ES)?(?![A-Z0-9])"


def _form_rx(form: str) -> str:
    """A printed spelling: a phrase word by word (its last word with a plural), an abbreviation only whole and never a
    sheet number's prefix (CO, not CO-101)."""
    f = _norm(form)
    parts = [p for p in re.split(r"[\s\-]+", f) if p]
    if not parts:
        return ""
    if len(parts) > 1:
        return (r"(?<![A-Z0-9])" + r"[\s\-]*".join(re.escape(p) for p in parts[:-1]) + r"[\s\-]*"
                + re.escape(_singular(parts[-1])) + r"(?:S|ES)?(?![A-Z0-9])")
    if len(re.sub(r"[^A-Z0-9]", "", f)) <= 3:
        return r"(?<![A-Z0-9])" + re.escape(f) + r"(?:'?S)?(?![A-Z0-9&])(?![\-.]\d{2})(?!\.?,?\s*(?:INC|LLC|LTD|CORP)\b)"
    return _word_rx(f)


def ask(query: str) -> dict | None:
    """The item a count asks for: {"phrase", "status", "head", "head_forms", "modifiers", "concept"} or None."""
    q = " ".join(str(query or "").split())
    m = _LEAD.search(q)
    rest = q[m.end():] if m else q
    end = _END.search(rest)
    phrase = (rest[:end.start()] if end else rest).strip()
    if not phrase:
        return None
    status = next((s for s, rx in _STATUS_ASK if rx.search(phrase)), "")
    words = [w for w in re.findall(r"[A-Za-z][A-Za-z'&.-]*[A-Za-z]|[A-Za-z]", phrase)]
    found = concepts.find(phrase)
    head_c = found[-1] if found else None
    after_words = [w.upper() for w in re.findall(r"[A-Za-z][A-Za-z'&-]*", phrase[head_c["span"][1]:])
                   if w.upper() not in _ASK_SKIP] if head_c else []
    if head_c and after_words:
        # "downspout connections": the thing counted is the last noun, the concept names its kind
        head_c = None
    if head_c:
        said = head_c["said"].upper()
        head_words = said.split()
        head_forms = list(dict.fromkeys([said, *(head_c["printed"])]))
        a, b = head_c["span"]
        before = phrase[:a]
        mods = [w.upper() for w in re.findall(r"[A-Za-z][A-Za-z'&-]*", before) if w.upper().strip(".") not in _ASK_SKIP]
    else:
        content = [w.upper() for w in words if w.upper().strip(".") not in _ASK_SKIP]
        if not content:
            return None
        head_words = [content[-1]]
        head_forms = [content[-1]]
        mods = content[:-1]
    mods = [x for x in mods if len(x) >= 3 and not re.fullmatch(r"[A-Z]{1,3}-?\d+\w*", x)]
    return {"phrase": phrase, "status": status, "head": " ".join(head_words), "head_forms": head_forms,
            "modifiers": mods, "concept": head_c["concept"] if head_c else ""}


def _head_rx(a: dict) -> re.Pattern:
    forms = [_form_rx(f) for f in a["head_forms"]]
    forms = [f for f in dict.fromkeys(forms) if f]
    return re.compile("|".join(f"(?:{f})" for f in sorted(forms, key=len, reverse=True)), re.I)


def _mod_rx(mod: str) -> re.Pattern:
    forms = [mod, *_MOD_FORMS.get(_singular(mod), ())]
    return re.compile("|".join(f"(?:{_form_rx(f)})" for f in forms), re.I)


_PREFIX = re.compile(
    r"(?:(?P<verb>\b(?:" + "|".join(v for _s, v in _VERB_STATUS) + r"))\s+)?"
    r"(?:(?P<qty>\(\s*\d{1,3}\s*\)|\b\d{1,3}\b(?!\s*['\"/.]|\s*-\s*\d)|\b(?:ONE|TWO|THREE|FOUR|FIVE|SIX|SEVEN|EIGHT|NINE|TEN|"
    r"ELEVEN|TWELVE)\b)\s*(?:[-–:]\s*|EA\.?\s+|EACH\s+)?)?"
    r"(?:(?P<status>NEW|PROPOSED|PROP\.|\(N\)|\(NEW\)|EXISTING|EXIST\.?|EX\.?|\(E\)|FUTURE|RELOCATED)\s+)?"
    r"(?P<mods>(?:[A-Z][A-Z'&./]*\s+){0,4}?)$", re.I)


def _verb_status(verb: str) -> str:
    v = _norm(verb)
    for s, rx in _VERB_STATUS:
        if re.fullmatch(rx, v, re.I):
            return s
    return ""


def read_callout(text: str, span: tuple[int, int]) -> dict:
    """What a printed line says about the item at ``span``: {"qty", "status", "mods", "why"} (qty None when it prints
    none; status "" when nothing governs it)."""
    s = _norm(text)
    a, b = span
    clause_start = max(s.rfind("/", 0, a), s.rfind(";", 0, a), s.rfind(",", 0, a)) + 1
    before = s[clause_start:a]
    after = s[b:]
    got = {"qty": None, "status": "", "mods": [], "verb": ""}
    m = _PREFIX.search(before)
    if m:
        mods = [w for w in m.group("mods").split() if w]
        if any(w.strip(".") in _UNITS for w in mods):
            m = None
        else:
            got["mods"] = mods
            if m.group("qty"):
                q = m.group("qty").strip("() ").upper()
                got["qty"] = _NUM_WORDS.get(q) if q in _NUM_WORDS else int(q)
                bare = (q.isdigit() or q in _NUM_WORDS) and not m.group("qty").startswith("(") and not re.search(
                    r"\d\s*(?:[-–:]|EA\b|EACH\b)", before[m.start("qty"):m.start("mods") or len(before)])
                if bare and not m.group("verb") and not m.group("status"):
                    # a bare number with nothing governing it is a detail or keynote number or stray text
                    # ("3 DOUBLE CLEANOUT / NO SCALE", "1 METAL GUTTER AND DOWNSPOUT", "§ 2 5 CO"), never a quantity
                    got["qty"] = None
            if m.group("status"):
                got["status"] = _STATUS_WORDS.get(m.group("status").upper(), "")
            if m.group("verb"):
                got["verb"] = m.group("verb")
                got["status"] = got["status"] or _verb_status(m.group("verb"))
    if not got["status"]:
        # the nearest status word in the clause before the item ("CONNECT NEW 8\" PVC TO EXISTING MANHOLE": existing)
        near = list(re.finditer(r"(?<![A-Z])(NEW|PROPOSED|EXISTING|EXIST\.?|EX\.|\(E\)|\(N\)|INSTALL|PROVIDE|TAP|"
                                r"REMOVE|ABANDON|RELOCATE)(?![A-Z])", before[-48:]))
        if near:
            w = near[-1].group(1)
            got["status"] = _STATUS_WORDS.get(w) or _verb_status(w)
    st = _STATUS_AFTER.match(after)
    if st:
        got["status"] = {"N": "new", "NEW": "new", "P": "new", "PROPOSED": "new"}.get(st.group(1).upper(), "existing")
    if got["qty"] is None:
        qa = _QTY_AFTER.match(after)
        if qa:
            got["qty"] = int(next(g for g in qa.groups() if g))
        else:
            ty = _TYP_OF.search(after[:40])
            if ty:
                got["qty"] = int(next(g for g in ty.groups() if g))
    if got["qty"] is not None and not 0 < got["qty"] <= 200:
        got["qty"] = None
    return got


def _passage(lines: list, li: int, prev: dict) -> list[str]:
    """The line with the lines printed above it (every line the index links to it, at most two) and under it."""
    out = [_norm(lines[j][0]) for j in (prev.get(li) or [])[:2]]
    out.append(_norm(lines[li][0]))
    nxt, seen = (lines[li][2] if len(lines[li]) > 2 else -1), {li}
    while isinstance(nxt, int) and 0 <= nxt < len(lines) and nxt not in seen and len(out) < 5:
        seen.add(nxt)
        out.append(_norm(lines[nxt][0]))
        nxt = lines[nxt][2] if len(lines[nxt]) > 2 else -1
    return out


def _box(page: dict, line) -> list | None:
    items = page.get("items") or []
    boxes = [items[i][1:5] for i, *_r in (line[1] if len(line) > 1 else ()) if isinstance(i, int) and i < len(items)]
    if not boxes:
        return None
    w = float(page.get("w") or 1) or 1.0
    h = float(page.get("h") or 1) or 1.0
    x0, y0 = min(b[0] for b in boxes), min(b[1] for b in boxes)
    x1, y1 = max(b[2] for b in boxes), max(b[3] for b in boxes)
    if max(x1, y1) > 1.5:
        x0, x1, y0, y1 = x0 / w, x1 / w, y0 / h, y1 / h
    return [round(x0, 4), round(y0, 4), round(x1, 4), round(y1, 4)]


def _below(page: dict, lines: list, li: int, box, cache: dict) -> str:
    """The text of the line printed directly under ``box`` (left edges aligned, the next row down): a callout the
    index read as two lines ("INSTALL 1 - DOWNSPOUT" over "CONNECTION")."""
    if "all" not in cache:
        cache["all"] = [(_box(page, ln), i) for i, ln in enumerate(lines)]
    h = max(box[3] - box[1], 0.002)
    best = None
    for b, i in cache["all"]:
        if b is None or i == li:
            continue
        overlap = min(b[2], box[2]) - max(b[0], box[0])
        aligned = abs(b[0] - box[0]) <= max(0.004, 2 * h) or abs(b[2] - box[2]) <= max(0.004, 2 * h) or \
            overlap >= 0.5 * min(b[2] - b[0], box[2] - box[0])
        if aligned and overlap > 0 and box[3] - h * 0.3 <= b[1] <= box[3] + h * 1.2:
            if best is None or b[1] < best[0]:
                best = (b[1], i)
    return _norm(lines[best[1]][0]) if best else ""


def _within(box, region, pad=0.002) -> bool:
    cx, cy = (box[0] + box[2]) / 2, (box[1] + box[3]) / 2
    return region[0] - pad <= cx <= region[2] + pad and region[1] - pad <= cy <= region[3] + pad


def _location(passage: list[str], at: int, label_rx: re.Pattern | None) -> dict:
    """The callout's station (same line, then the line above, then the lines under it), its label and rim."""
    order = [at] + list(range(at - 1, -1, -1)) + list(range(at + 1, len(passage)))
    loc = {}
    for i in order:
        m = _STATION.search(passage[i])
        if m:
            loc["station"] = f"{int(m.group(1))}+{m.group(2)}"
            if m.group(3):
                loc["offset"] = f"{m.group(3)}' {m.group(4)[:2].upper()}"
            break
    for i in order:
        m = _RIM.search(passage[i])
        if m:
            loc["rim"] = m.group(1)
            break
    if label_rx is not None:
        # a label on the item's own line or above it (MH-3 over its callout); a line under it is often the next callout
        for i in order[:at + 1]:
            m = label_rx.search(passage[i])
            if m:
                loc["label"] = _norm(m.group(0)).replace(" ", "")
                break
    return loc


def _legend_run(lines: list, li: int, prev: dict, head_rx, status_rx) -> bool:
    """A line in a run of "<status> <thing>" lines (a legend printed without a recorded legend box)."""
    near = list(prev.get(li) or []) + [lines[li][2] if len(lines[li]) > 2 else -1]
    for j in near:
        if isinstance(j, int) and 0 <= j < len(lines):
            t = _norm(lines[j][0])
            if status_rx.match(t) and len(t.split()) <= 6 and not _STATION.search(t):
                return True
    return False


def _sheets(v) -> dict:
    out = {}
    for k, e in v.E.items():
        if e.get("kind") != "sheet":
            continue
        f = e.get("facts") or {}
        out[k[6:]] = f
    return out


def callout_counts(v, project_dir: Path, query: str, sheet_ids=None, *, allow_bare: bool = False) -> dict:
    """The item's count from the callouts that name it (see the module doc); {} when no callout names it."""
    from . import inputs
    from .answers import _sheet_text_boxes
    a = ask(query)
    if not a:
        return {}
    head_rx = _head_rx(a)
    mod_rxs = {m: _mod_rx(m) for m in a["modifiers"]}
    abbrs = [f for f in a["head_forms"] if re.fullmatch(r"[A-Z]{2,5}", f)]
    label_rx = re.compile(r"(?<![A-Z0-9])(?:" + "|".join(map(re.escape, sorted(abbrs, key=len, reverse=True)))
                          + r")\s*(?:NO\.?\s*|#\s*)?-?\s*[A-Z]?\d{1,3}[A-Z]?(?![\d'\".]|\s*\+)", re.I) if abbrs else None
    status_rx = re.compile(r"^(?:NEW|PROPOSED|EXISTING|EX\.?|\(E\)|\(N\))\s+[A-Z]", re.I)
    d = Path(project_dir)
    proj = inputs.project(d)
    try:
        books, _pending, _st = inputs.spec_books(d, proj)
        book_shas = {b.get("source_sha256") for b in books}
    except Exception:   # noqa: BLE001
        book_shas = set()
    meta = _sheets(v)
    try:
        from .specs import spec_sheet_keys
        spec_sheets = spec_sheet_keys(v.r)      # specifications printed on sheets: requirements, never instances
    except Exception:   # noqa: BLE001
        spec_sheets = set()
    want = set(sheet_ids or ())
    files = [e for e in proj.get("source_files") or [] if isinstance(e, dict) and e.get("name") and e.get("kind") != "attachment"
             and str(e["name"]).lower().endswith(".pdf") and not e.get("superseded_by") and e.get("sha256") not in book_shas]
    t0 = time.monotonic()
    n_pages, partial = 0, False
    found, sheets_read = [], []
    for fobj in files:
        pages = inputs.pages(d, fobj.get("sha256") or "")
        if not pages:
            continue
        name = Path(str(fobj["name"])).name
        for p in pages:
            if n_pages >= MAX_PAGES or time.monotonic() - t0 > TIME_BUDGET_S:
                partial = True
                break
            pno = int(p.get("page") or 1)
            sid = name if pno <= 1 else f"{name}#{pno}"
            if want and sid not in want:
                continue
            f = meta.get(sid) or {}
            if f.get("superseded_by") or sid in spec_sheets:
                continue
            n_pages += 1
            lines = p.get("lines") or []
            if not lines:
                continue
            sheets_read.append(v.number.get(sid, sid))
            skip = None
            prev = None
            boxes_cache: dict = {}
            for li, line in enumerate(lines):
                text = _norm(line[0] if line else "")
                if not text or not head_rx.search(text):
                    continue
                if skip is None:
                    skip = [b for b in _sheet_text_boxes(v, sid)]
                    prev = {}
                    for i, ln in enumerate(lines):
                        if len(ln) > 2 and isinstance(ln[2], int) and ln[2] >= 0:
                            prev.setdefault(ln[2], []).append(i)
                box = _box(p, line)
                for hm in head_rx.finditer(text):
                    tail = text[hm.end():]
                    wrapped = ""
                    if not tail.strip(" S.,;:-") and box:
                        # the callout wrapped onto the next row ("CONCRETE FILLED METAL BOLLARDS, / TYP OF 8")
                        wrapped = _below(p, lines, li, box, boxes_cache)
                        tail = " " + wrapped
                    if re.search(r"\b(?:SHEETS?|SHT\.?|DWG\.?|DRAWING|DETAIL|SEE|REF\.?|ON)\s*$", text[:hm.start()]):
                        continue        # "ON SHEET CO.0", "SEE DETAIL": a reference, not the item
                    if _PART_OF.match(tail):
                        continue        # a part of the item ("DOWNSPOUT CONNECTION", "MANHOLE COVER"), not the item
                    c = read_callout(text + (" " + wrapped if wrapped else ""), hm.span())
                    # a printed form's own kind words ("SANITARY MANHOLE" read as the item) are its modifiers
                    heads = {_singular(h) for h in a["head"].split()}
                    c["mods"] += [w for w in _norm(hm.group(0)).split() if _singular(w) not in heads and len(w) > 2
                                  and not re.fullmatch(r"[A-Z]{2,5}", w) or w in _MOD_FORMS]
                    passage = _passage(lines, li, prev)
                    at = len((prev.get(li) or [])[:2])
                    loc = _location(passage, at, label_rx)
                    whole = " / ".join(passage)
                    in_box = bool(box and any(_within(box, r) for r in skip))
                    located = bool(loc.get("station") or loc.get("label") or loc.get("rim"))
                    # a sentence (a general note, a specification paragraph) is not a callout; a callout is short
                    sentence = (bool(_SENTENCE.search(text)) and len(text) > 40) or (len(text.split()) > 14 and not located)
                    titled = (bool(_TITLE.search(text)) and not c["status"]) or any(
                        _SCALE_LINE.match(t) for t in passage[at + 1:at + 2])
                    if not (c["status"] or c["qty"] is not None):
                        continue        # a mention, a title or an abbreviation list: not a callout
                    if in_box or titled or (sentence and c["qty"] is None):
                        continue        # a schedule row, legend entry or note's text; a general note's sentence
                    if not located and c["qty"] is None and not allow_bare:
                        continue
                    if not located and c["qty"] is None and _legend_run(lines, li, prev, head_rx, status_rx):
                        continue        # "EXISTING SANITARY MANHOLE / PROPOSED SANITARY MANHOLE": a legend
                    # the question's other words ("sanitary"): printed in the callout, else unconfirmed; a callout
                    # naming another kind of the item ("STORM MANHOLE" for sanitary) is not this item
                    missing = [m for m, rx in mod_rxs.items() if not rx.search(whole) and not rx.search(str(f.get("title") or ""))]
                    other_kind = bool(missing) and bool([w for w in c["mods"] if w.strip(".") not in _UNITS
                                                         and not any(rx.search(w) for rx in mod_rxs.values())])
                    if other_kind:
                        continue
                    found.append({"sheet": v.number.get(sid, sid), "sheet_id": sid, "page": pno, "text": whole[:240],
                                  "line": text[:160], "qty": c["qty"], "status": c["status"] or "unstated",
                                  "bbox_norm": box, **loc, **({"not_printed": missing} if missing else {})})
    if not found:
        return {}
    # dedupe: one instance per station, label or rim across sheets (plan and profile); else per place on a sheet
    groups: dict = {}
    for x in found:
        if x.get("station"):
            key = ("sta", x["status"], x["station"])
        elif x.get("label"):
            key = ("label", x["status"], x["label"])
        elif x.get("rim"):
            key = ("rim", x["status"], x["rim"])
        elif (x["qty"] or 1) > 1:
            key = ("stated", x["status"], x["line"])            # the same stated quantity printed on two sheets
        else:
            b = x.get("bbox_norm") or [0, 0, 0, 0]
            key = ("at", x["status"], x["sheet_id"], round(b[0], 2), round(b[1], 2))
        g = groups.get(key)
        if g is None:
            groups[key] = {**x, "sheets": [x["sheet"]], "printed_times": 1}
        else:
            g["printed_times"] += 1
            if x["sheet"] not in g["sheets"]:
                g["sheets"].append(x["sheet"])
            if g.get("qty") is None and x.get("qty") is not None:
                g["qty"] = x["qty"]
    insts = list(groups.values())
    want_status = a["status"]
    confirmed = [g for g in insts if not g.get("not_printed")]
    unconfirmed = [g for g in insts if g.get("not_printed")]
    by_status: dict = {}
    for g in confirmed:
        by_status[g["status"]] = by_status.get(g["status"], 0) + (g.get("qty") or 1)
    counted = [g for g in confirmed if not want_status or g["status"] == want_status]
    located = [g for g in counted if g.get("station") or g.get("label") or g.get("rim")]
    unlocated = [g for g in counted if g not in located]
    total = sum(g.get("qty") or 1 for g in (located or unlocated))
    out = {"item": a["phrase"], "head": a["head"], "status_asked": want_status or "any", "total": total,
           "by_status": by_status, "instances": [_view(g) for g in (located or unlocated)][:MAX_INSTANCES],
           "sheets_read": list(dict.fromkeys(sheets_read)), "partial": partial,
           "how": ("read from the printed callouts that name it: one per station / label / rim across sheets (a plan "
                   "and its profile printing the same one count once), a printed quantity (\"(2)\", \"2 EA\", "
                   "\"TYP OF 4\") as that many; schedule rows, legends, detail titles and general notes are not counted; "
                   "an item drawn without a callout is not in it")}
    if located and unlocated:
        out["also_printed_without_location"] = [_view(g) for g in unlocated][:12]
    if not located and unlocated:
        per: dict = {}
        for g in unlocated:
            for s in g.get("sheets") or []:
                per[s] = per.get(s, 0) + (g.get("qty") or 1)
        # no station or label to tell one instance from another: an item shown on two sheets would be listed twice
        out["without_location"] = per
    others = [g for g in confirmed if g not in counted]
    if others:
        out["not_counted_other_status"] = [_view(g) for g in others][:12]
    if unconfirmed:
        out["unconfirmed"] = [_view(g) for g in unconfirmed if not want_status or g["status"] == want_status][:12]
    if a["concept"]:
        out["concept"] = a["concept"]
        out["searched"] = a["head_forms"][:12]
    if not counted:
        out["total"] = 0
    return out


def _view(g: dict) -> dict:
    keep = ("status", "qty", "station", "offset", "label", "rim", "sheets", "sheet_id", "page", "text", "bbox_norm",
            "printed_times", "not_printed")
    return {k: g[k] for k in keep if g.get(k) not in (None, "", [])}
