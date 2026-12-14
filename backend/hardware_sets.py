"""Door hardware sets as the drawings print them: each set's items and quantities, the doors the schedule puts on it, and
the items totalled over the job. Deterministic, no model call.

Why (owner 2026-10-28, door detection on three real sets: "wins would be identifying door type, hardware, and additional
needed items for install"): doors_windows_takeoff counted doors per hardware SET but never read what a set holds, so the
hinges, closers, exit devices and thresholds a door/frame/hardware estimator prices came back as a set number only.

Two layouts are read from the sheet's words (the plan index reads neither as a table it can use):
  legend boxes   "HW SET #1 - UNIT ENTRY      QTY" over "HINGES  3", "CLOSURE  1" ... side by side in columns (a
                 multifamily A-6.0)
  bullet lists   "SET 1" / "DOOR TAG(S): E100 &E101" over "• HINGE(S)", "• CLOSER" ... (a bank renovation's A6.01)
A line under a set that states no quantity keeps qty None: the total says how many doors carry it, never a guessed count.
Sets written in the specification (08 71 00) and not on the drawings are not read here; the result says so.
"""
from __future__ import annotations

import re
from collections import Counter, defaultdict
from pathlib import Path

_HEADING = re.compile(r"^(?:H\.?W\.?|HDWR?\.?|HARDWARE)?\s*(?:SET|GROUP|GRP)\s*(?:NO\.?|#)?\s*#?\s*"
                      r"(\d{1,3}(?:\.\d{1,2})?|[A-Z]{1,2}-?\d{1,3})\b\s*[-–—:]?\s*(.*?)\s*(?:QTY\.?|QUANTITY)?$", re.I)
_HEAD_START = re.compile(r"^(?:H\.?W\.?|HDWR?\.?|HARDWARE)?\s*(?:SET|GROUP|GRP)\s*(?:NO\.?|#)?\s*#?\s*(?:\d|[A-Z]{1,2}-?\d)"
                         r"|^#\s?\d{1,3}[A-Z]?\s+[A-Z]", re.I)
# "#1 GUEST ENTRY" over "3 HINGES": a hotel's A8.01 numbers its sets with no SET word (read on a page of three or more)
_HASH_HEAD = re.compile(r"^#\s?(\d{1,3}[A-Z]?)\s+([A-Z][^#]*?)\s*$")
_DRAWING_NOTE = re.compile(r"\bBALANCE\s+OF\b|\bREQUIRED\s+BY\b|\bBY\s+(?:MFR|MANUFACTURER|DOOR\s+SUPPLIER|OTHERS)\b", re.I)
_LEADS = {"SEE", "PER", "TO", "AND", "OR", "WITH", "DOOR", "HARDWARE", "HW", "HDW", "HDWR"}   # "SEE HARDWARE SET 2" is prose
_PAGE_HINT = re.compile(r"\bHARDWARE\s+(?:SETS?|GROUPS?|LEGEND|SCHEDULE)\b|\bH\.?W\.?\s+SET\s*#?\s*\d|\bHDWR?\.?\s+SET\b", re.I)
_TAGS = re.compile(r"^(?:DOOR\s+)?(?:TAG|MARK|DOOR|OPENING)S?(?:\(S\))?\s*(?:NO\.?|#)?\s*:\s*(.*)$", re.I)
_BULLET = "•·▪●○◦-–*► \t"
_QTY_TAIL = re.compile(r"^(.*?\S)\s+(\d{1,3})(?:\s*(?:EA|PR|SET|PAIR)S?\.?)?$", re.I)
_QTY_HEAD = re.compile(r"^(\d{1,3}(?:\.\d{1,2})?)(?![-.]\d{3}[-.]\d{4}\b)\s*(?:EA(?:CH)?\.?|PR\.?|PAIRS?|SETS?)?\s*(?:[-–x×]\s*|\s(?=[A-Za-z\"]))(\S.*)$", re.I)
_BY_OTHERS = re.compile(r"\bBY\s+(?:DOOR|FRAME|OTHERS|OWNER|SECURITY|ELECTRICAL|G\.?C|DIVISION|SUPPLIER|MANUFACTURER)|\bBALANCE\s+OF\b", re.I)
# What a hardware set holds. A "#n" grid box none of whose lines names one of these is not a set: live 2026-12-03, a
# restaurant's finish legend ("POLYBLEND GROUT #60 CHARCOAL" over a rep's phone number) read as set 60, qty 931.
_HW_WORDS = re.compile(r"HINGE|CLOS(?:ER|URE)|LOCK|LATCH|LEVER|KNOB|PASSAGE|PRIVACY|STOREROOM|CLASSROOM|DEADBOLT|CYLINDER|"
                       r"\bSTOPS?\b|HOLDER|HOLD[- ]?OPEN|SILENCER|THRESHOLD|SWEEP|WEATHER|GASKET|SEAL|ASTRAGAL|KICK|"
                       r"\bPULL|\bPUSH|EXIT|PANIC|FLUSH\s+BOLT|COORDINATOR|STRIKE|VIEWER|PEEP|OPERATOR|BUMPER|DOOR|"
                       r"HARDWARE|HDWR|CARD\s+READER|ELECTRIFIED|ELECTRONIC|KEYPAD|ESCUTCHEON|TRIM|PIVOT|DUMMY|"
                       r"\bPLATE|\bBOLT|\bKEY", re.I)
_NOTE_WORDS = 9             # a line this long under a set is a note about it, not an item
MAX_SETS = 60


def norm_set(v) -> str:
    """'4.0' / '04' / '#4' / 'SET 4' -> '4'; 'A-1' -> 'A1'. The key schedule cells and set headings meet on."""
    t = re.sub(r"^(?:H\.?W\.?|HDWR?\.?|HARDWARE)?\s*(?:SET|GROUP|GRP)?\s*(?:NO\.?)?\s*#?\s*", "", str(v or "").strip(), flags=re.I)
    t = t.upper().replace("-", "").replace(" ", "")
    m = re.fullmatch(r"0*(\d+)(?:\.0+)?", t)
    return m.group(1) if m else t


def _lines(words, W: float, H: float) -> list[dict]:
    """The page's words as level lines: {text, x0, x1, y0, y1, words}, top to bottom, split where a set heading starts. A
    word stays with its line by its vertical centre; turned words (taller than wide in points) are left out: set legends
    are written level."""
    ws = [w for w in words if str(w[4]).strip() and (len(str(w[4]).strip()) == 1 or (w[2] - w[0]) >= 0.6 * (w[3] - w[1]))]
    ws.sort(key=lambda w: ((w[1] + w[3]) / 2, w[0]))
    lines: list[dict] = []
    for w in ws:
        cy, h = (w[1] + w[3]) / 2, w[3] - w[1]
        for ln in reversed(lines[-40:]):
            # one line per height across the sheet: a legend's quantities sit far right of their items, and the columns
            # below (each set's span) take only their own words
            if abs(ln["cy"] - cy) <= 0.45 * max(h, ln["h"]):
                ln["words"].append(w)
                ln["x1"] = max(ln["x1"], w[2])
                ln["y0"], ln["y1"] = min(ln["y0"], w[1]), max(ln["y1"], w[3])
                break
        else:
            lines.append({"words": [w], "x0": w[0], "x1": w[2], "y0": w[1], "y1": w[3], "cy": cy, "h": h})
    out = []
    for ln in lines:
        ln["words"].sort(key=lambda w: w[0])
        # legends side by side share a line: a set heading that starts after a gap begins a line of its own
        start = 0
        for j in range(1, len(ln["words"]) + 1):
            if j < len(ln["words"]):
                w, prev = ln["words"][j], ln["words"][j - 1]
                rest = " ".join(str(x[4]) for x in ln["words"][j:j + 4])
                # "HW SET #4" starts a heading wherever it sits; a bare "SET 1" only after a gap ("LEVER PASSAGE SET  1"
                # is an item and its quantity)
                gap = w[0] - prev[2]
                if not (_HEAD_START.match(rest) and (gap > 3 * ln["h"] or str(prev[4]).upper() not in _LEADS
                        and (re.match(r"(?:H\.?W|HDW|HARDWARE)", rest, re.I) or gap > 1.0 * ln["h"]))):
                    continue
            ws_ = ln["words"][start:j]
            out.append({"words": ws_, "x0": ws_[0][0], "x1": max(x[2] for x in ws_), "y0": min(x[1] for x in ws_),
                        "y1": max(x[3] for x in ws_), "cy": ln["cy"], "h": ln["h"],
                        "text": " ".join(str(x[4]) for x in ws_).strip()})
            start = j
    return out


_TABLE_HEAD = re.compile(r"^\s*((?:\d{2,4}[A-Z]?\s*-\s*[^/]+?)(?:\s*/\s*(?:\S\s+)?\d{2,4}[A-Z]?\s*-\s*[^/]+?)*)\s*$")
_TABLE_QTY = re.compile(r"^(\d{1,3})(?:\s*-\s*(\d)/(\d))?(?:\s*(?:PR|PAIR|SET|EA)S?\.?)?$", re.I)


def _table_sets(lines: list[dict], sheet: str, number: str) -> list[dict]:
    """Hardware sets drawn as one table each: a heading named for the door ("100-STOREFRONT ENTRY", "108-MEN'S TOILET /
    109-WOMEN'S TOILET") over ITEM | QUANTITY | FINISH | MANUFACTURER | MODEL columns (a retail fit-out's A2.4). Each row is
    anchored on its quantity ("3 PR.", "1-1/2 PR." = 1.5, "1 SET"); the ITEM words nearest it by height, wrapped over two
    lines or not, are its item."""
    out = []
    for i, ln in enumerate(lines):
        if "ITEM" not in [str(w[4]).upper() for w in ln["words"]]:
            continue
        # a header word set a hair lower or higher is on a line of its own: the header is every word that close
        ws = sorted((w for o in lines if abs(o["cy"] - ln["cy"]) <= 0.7 * ln["h"] for w in o["words"]), key=lambda w: w[0])
        upper = [str(w[4]).upper().strip(":#") for w in ws]
        if not ({"QUANTITY", "QTY", "QTY."} & set(upper)):
            continue
        # tables side by side share the header line: each ITEM with the QUANTITY after it is one table
        for ii in [k for k, u in enumerate(upper) if u == "ITEM"]:
            qi = next((k for k in range(ii + 1, len(ws)) if upper[k] in ("QUANTITY", "QTY", "QTY.")), None)
            if qi is None or "ITEM" in upper[ii + 1:qi]:
                continue
            right = next((ws[k][0] for k in range(qi + 1, len(ws)) if upper[k] == "ITEM"), float("inf"))
            # the table ends where its own header words stop (ITEM QUANTITY FINISH MANUFACTURER MODEL #)
            k = qi
            while k + 1 < len(ws) and ws[k + 1][0] - ws[k][2] <= 6 * ln["h"] and upper[k + 1] != "ITEM":
                k += 1
            right = min(right, ws[k][2] + 2 * ln["h"])
            out += _one_table(lines, i, ln, ws[ii], ws[qi], ws[qi + 1][0] if qi + 1 < len(ws) else None, right, sheet, number)
    return out


def _one_table(lines, i, ln, it, q, nxt, right, sheet, number) -> list[dict]:
    """One hardware table of _table_sets: its ITEM and QUANTITY header words, the next header word (FINISH) after them and
    the left edge of the next table on the same line (``right``)."""
    out = []
    if not (0 < q[0] - it[2] < 30 * ln["h"]):
        return out
    nxt = nxt if nxt is not None else q[2] + 4 * ln["h"]
    lh = ln["h"]
    x0, x_q0, x_q1 = it[0] - 3 * lh, q[0] - 0.6 * lh, nxt - 0.3 * lh     # long items start left of the centred ITEM
    # the heading: the nearest line above, over the same columns, written "<door>-<NAME>"
    head, best, head_x0 = None, None, x0
    for o in lines[:i]:
        cw = [w for w in o["words"] if x0 - lh <= w[0] < right - 0.5 * lh]       # the line's words over this table only
        if not cw:
            continue
        y1 = max(w[3] for w in cw)
        t = " ".join(str(w[4]) for w in cw).strip()
        if y1 <= ln["y0"] + 0.2 * lh and ln["y0"] - y1 <= 4 * lh and _TABLE_HEAD.match(t) and (best is None or y1 > best):
            head, best, head_x0 = t, y1, min(w[0] for w in cw)
    if not head:
        return out
    x0 = max(x0, head_x0 - 0.2 * lh)    # the table starts at its heading's edge: a neighbour's MODEL column is not its ITEM
    ids = re.findall(r"(\d{2,4}[A-Z]?)\s*-\s*([^/]+)", head)
    # rows: every quantity under the header, down to the next table's header or heading in these columns
    below = []
    for o in lines[i + 1:]:
        cw = [w for w in o["words"] if x0 - lh <= w[0] < x_q1]
        if not cw:
            continue
        t = " ".join(str(w[4]) for w in cw).upper()
        if "ITEM" in t.split() or _TABLE_HEAD.match(" ".join(str(w[4]) for w in o["words"] if x0 - lh <= w[0] < right)) and \
                not any(x_q0 <= w[0] < x_q1 for w in cw):
            break
        below.append((o, cw))
    anchors = []
    for o, cw in below:
        qt = " ".join(str(w[4]) for w in cw if x_q0 <= w[0] < x_q1).strip()
        m = _TABLE_QTY.match(qt)
        if m:
            qty = int(m.group(1)) + (int(m.group(2)) / int(m.group(3)) if m.group(2) else 0)
            anchors.append({"y": (o["y0"] + o["y1"]) / 2, "qty": int(qty) if float(qty).is_integer() else qty, "words": []})
        elif re.fullmatch(r"[-–—]", qt):
            anchors.append({"y": (o["y0"] + o["y1"]) / 2, "qty": None, "words": []})     # "-": the row states none
    if not anchors:
        return out
    for o, cw in below:
        for w in cw:
            if w[0] < x_q0:
                cy = (w[1] + w[3]) / 2
                a = min(anchors, key=lambda a: abs(a["y"] - cy))
                if abs(a["y"] - cy) <= 1.6 * lh:
                    a["words"].append(w)
    # item text is left-aligned in its column: a word that ends left of the column's common left edge is a neighbour's
    # overflow (a retail A2.4: "(BY S.F." and "BTM.)" from the next table's MODEL cells)
    lefts = sorted(min(w[0] for w in a["words"]) for a in anchors if a["words"])
    if lefts:
        edge = lefts[len(lefts) // 2]
        for a in anchors:
            a["words"] = [w for w in a["words"] if w[2] > edge + 0.2 * lh]
            # a wrapped line of the item sits in the item's cell (left-aligned at the edge or centred under ITEM); a line
            # beside it that is neither is a neighbour's overflow ("BTM.)")
            rows: dict = {}
            for w in a["words"]:
                rows.setdefault(round((w[1] + w[3]) / 2 / (0.5 * lh)), []).append(w)
            mid = (it[0] + it[2]) / 2
            a["words"] = [w for k, ws_ in rows.items() for w in ws_
                          if abs(k * 0.5 * lh - a["y"]) <= 0.5 * lh or min(x[0] for x in ws_) >= edge - 0.3 * lh
                          or abs((min(x[0] for x in ws_) + max(x[2] for x in ws_)) / 2 - mid) <= 1.5 * lh]
    items = []
    for a in anchors:
        a["words"].sort(key=lambda w: ((w[1] + w[3]) / 2 > a["y"] + 0.3 * lh, (w[1] + w[3]) / 2 < a["y"] - 0.3 * lh and 0, w[1], w[0]))
        text = _clean(" ".join(str(w[4]) for w in sorted(a["words"], key=lambda w: (round(w[1] / (0.6 * lh)), w[0]))))
        if text:
            items.append({"item": text.upper(), "qty": a["qty"]})
    for sid, name in ids:
        out.append({"set": sid, "key": norm_set(sid), "name": _clean(name).upper(), "items": [dict(x) for x in items],
                    "notes": [], "tags": [], "sheet": sheet,
                    "ref": f"hardware set {sid}" + (f" ({number})" if number else f" ({sheet})")})
    return out


def _hash_sets(words, W: float, H: float, sheet: str, number: str) -> list[dict]:
    """Sets drawn as a grid of boxes, each headed "#n NAME" with "3 HINGES" lines under it and no SET word (a hotel's
    A8.01: three columns of boxes, the notes and title block beside them). Each heading word "#n" starts a box; its column
    runs to the next column of headings; its lines are built from that column's words alone (lines built across the sheet
    smear the boxes beside it into one another)."""
    def after_set(w):           # "HW SET #1": a SET heading, read by read_page's own headings
        return any(str(o[4]).upper() in ("SET", "GROUP", "GRP", "NO.", "NO") and 0 <= w[0] - o[2] <= 2 * (w[3] - w[1])
                   and abs((o[1] + o[3]) / 2 - (w[1] + w[3]) / 2) <= 0.4 * (w[3] - w[1]) for o in words)
    heads = [w for w in words if re.fullmatch(r"#\d{1,3}[A-Z]?", str(w[4]))]
    if len(heads) < 3 or sum(1 for w in heads if after_set(w)) > len(heads) // 2:
        return []
    h = sorted(w[3] - w[1] for w in heads)[len(heads) // 2]
    cols = []
    for x in sorted(w[0] for w in heads):
        if not cols or x - cols[-1] > 4 * h:
            cols.append(x)
    if len(heads) < 2 * len(cols):
        return []               # numbered notes ("#1", "#2" once each) are not a grid of sets
    span = sorted(b - a for a, b in zip(cols, cols[1:]))
    width = span[len(span) // 2] if span else 20 * h
    out = []
    for hd in heads:
        ci = min(range(len(cols)), key=lambda k: abs(cols[k] - hd[0]))
        # boxes start at their headings' edge: a neighbour's last word reaching a few points over is not this box's
        x_lo, x_hi = cols[ci] - 0.2 * h, (cols[ci + 1] if ci + 1 < len(cols) else cols[ci] + width) - 0.2 * h
        below = [o[1] for o in heads if o is not hd and x_lo <= o[0] < x_hi and o[1] > hd[1] + 0.5 * h]
        y_hi = min(below) if below else H
        cw = [w for w in words if x_lo <= w[0] < x_hi and hd[1] - 0.3 * h <= (w[1] + w[3]) / 2 <= y_hi - 0.2 * h]
        rows: list = []
        for w in sorted(cw, key=lambda w: ((w[1] + w[3]) / 2, w[0])):
            cy = (w[1] + w[3]) / 2
            if rows and abs(rows[-1]["cy"] - cy) <= 0.45 * h:
                rows[-1]["w"].append(w)
            else:
                rows.append({"cy": cy, "w": [w]})
        name, items, notes, last = "", [], [], hd[3]
        for k, r in enumerate(rows):
            ws_ = sorted(r["w"], key=lambda w: w[0])
            if k == 0:
                name = _clean(" ".join(str(w[4]) for w in ws_ if w is not hd)).upper()
                continue
            if min(w[1] for w in ws_) - last > 2.5 * h:
                break
            last = max(w[3] for w in ws_)
            raw = " ".join(str(w[4]) for w in ws_).strip()
            text = _clean(raw)
            m = _QTY_HEAD.match(text)
            if raw.startswith("*"):
                notes.append(text.upper())                          # "**HDWR FINISH TO BE BLACK"
                continue
            if not m and not items and not notes and not _DRAWING_NOTE.search(text):
                name = (name + " " + text.upper()).strip()           # the heading wrapped: "PBX, BREAK ROOM, OFFICES, / FOOD PREP"
                continue
            if m and not _DRAWING_NOTE.search(text):
                q = float(m.group(1))
                items.append({"item": _clean(m.group(2)).upper(), "qty": int(q) if q.is_integer() else q})
            elif text and (text.startswith("*") or _DRAWING_NOTE.search(text) or len(text.split()) >= 6):
                notes.append(text.upper())
            elif text:
                items.append({"item": text.upper(), "qty": None})     # "MAGNETIC HOLD OPEN": an item, no quantity printed
        if (items or notes) and _HW_WORDS.search(" ".join([i["item"] for i in items] + notes)):
            sid = str(hd[4]).lstrip("#")
            out.append({"set": sid, "key": norm_set(sid), "name": name, "items": items, "notes": notes, "tags": [],
                        "sheet": sheet, "ref": f"hardware set {sid}" + (f" ({number})" if number else f" ({sheet})")})
    return out


def _spec_line(text: str, items: list, notes: list, state: dict) -> str:
    """What a specification line under a set heading is: "item" (a quantity leads it), "name" (before the first item: what
    the set serves and its doors), "end" (the section moves on), or "" when it was kept as a note or folded into the line
    before it (a catalog number wrapped onto its own line extends its item; a note's next line extends the note). Notes:
    "BALANCE OF HARDWARE BY DOOR SUPPLIER", "SMOKE GASKET BY DOOR SUPPLIER" and the like (hardware by others)."""
    # an article ("3.1 INSTALLATION": x.1 and up, a short caps title) ends the sets; "3.0 HINGE FBB179" is a quantity
    if re.match(r"(?:PART\s+\d|END\s+OF\s+SECTION)", text, re.I) or re.fullmatch(r"\d{1,2}\.[1-9]\d?\s+[A-Z][A-Z &,/-]{3,40}", text) \
            or re.search(r"\bHARDWARE\s+SCHEDULE\b", text, re.I):
        return "end"            # the section moves on, or the next schedule's title ("CLUBHOUSE HARDWARE SCHEDULE")
    if _QTY_HEAD.match(text) and not _BY_OTHERS.search(text):
        state["last"] = "item"
        return "item"
    if not items and not notes and not _BY_OTHERS.search(text):
        return "name"
    if state["last"] == "note" and notes and not _BY_OTHERS.search(text):
        notes[-1] += " " + text.upper()
    elif state["last"] == "item" and items and len(text.split()) <= 5 and not _BY_OTHERS.search(text) \
            and len(items[-1]["item"]) < 120:
        items[-1]["item"] += " " + text.upper()
    else:
        notes.append(text.upper())
        state["last"] = "note"
    return ""


def _clean(text: str) -> str:
    return re.sub(r"\s+", " ", text.strip(_BULLET)).strip()


def read_page(words, W: float, H: float, sheet: str, number: str = "", spec: bool = False) -> list[dict]:
    """The hardware sets printed on one page: [{set, key, name, items: [{item, qty}], notes, tags, sheet, ref}]. ``spec``:
    a specification page (one column across the page, quantities leading the items, a description line under each
    heading)."""
    lines = _lines(words, W, H)
    tables = [] if spec else _table_sets(lines, sheet, number)
    if not spec:
        boxed = _hash_sets(words, W, H, sheet, number)
        if boxed:
            return tables + boxed
    heads = []
    hashed = False
    for i, ln in enumerate(lines):
        if len(ln["text"].split()) > 10:
            continue
        m = _HEADING.match(ln["text"]) or (_HASH_HEAD.match(ln["text"]) if hashed else None)
        if not m:
            continue
        name = _clean(m.group(2) or "")
        if re.search(r"\bSCHEDULE\b", name, re.I):
            continue            # "HARDWARE SET SCHEDULE" is a title, not a set
        heads.append({"i": i, "set": m.group(1), "name": name, "line": ln})
    if not heads:
        return tables
    out = list(tables)
    for k, hd in enumerate(heads):
        hl = hd["line"]
        lh = max(hl["h"], 1.0)
        # the set's column: from its heading's left edge to the next heading on the same level to the right (or its QTY word)
        right = [o["line"]["x0"] for o in heads if o is not hd and abs(o["line"]["cy"] - hl["cy"]) <= lh and o["line"]["x0"] > hl["x0"]]
        # a lone list: an eighth of a drawing's width; a specification's column runs across its page
        x_hi = min(right) - 0.5 * lh if right else (0.97 * W if spec else hl["x0"] + 0.12 * W)
        x_hi = max(x_hi, hl["x1"])
        x_lo = 0.0 if spec else hl["x0"] - 2.5 * lh     # a specification's items may start left of an indented heading
        qty_col = bool(re.search(r"\b(?:QTY\.?|QUANTITY)$", hl["text"], re.I))
        if qty_col:
            # a legend box whose QTY header closes the heading: its quantities sit under that word and the box ends there
            # (the next box's heading starts right after it; its numbers must not be read as this box's, nor these as its)
            x_lo, x_hi = hl["x0"] - 0.5 * lh, hl["x1"] + 0.3 * lh
        below = [o["line"]["y0"] for o in heads if o is not hd and o["line"]["y0"] > hl["y1"] - 0.2 * lh
                 and o["line"]["x0"] < x_hi and o["line"]["x1"] > hl["x0"] - 2 * lh]
        y_hi = min(below) if below else H
        items, notes, tags, last_y = [], [], [], hl["y1"]
        name = hd["name"]
        state = {"last": None}
        col = []
        for ln in lines:
            if ln is hl:
                continue
            cw = [w for w in ln["words"] if x_lo <= w[0] < x_hi]      # this set's words on the line, nobody else's
            if not cw:
                continue
            y0, y1 = min(w[1] for w in cw), max(w[3] for w in cw)
            if y0 >= hl["y1"] - 0.2 * lh and y1 <= y_hi + 0.2 * lh:
                col.append((y0, y1, cw))
        col.sort(key=lambda c: c[0])
        for y0, y1, cw in col:
            if not spec and y0 - last_y > 2.5 * lh:
                break           # a gap: the set's list ended (a specification's sets end at the next heading instead)
            if not spec and min(w[0] for w in cw) > hl["x0"] + 8 * lh:
                continue        # text that starts far right of the list (a title block beside it) is not an item
            text = " ".join(str(w[4]) for w in cw).strip()
            if text.startswith("*") and items:
                break           # "* OPERATION DESCRIPTION": a footnote under the sets ends the list
            if text.startswith("*") or (not spec and not _QTY_HEAD.match(_clean(text)) and _DRAWING_NOTE.search(text)):
                notes.append(_clean(text).upper())     # "**HDWR FINISH TO BE BLACK", "BALANCE OF HARDWARE REQUIRED BY MFR"
                last_y = y1
                continue
            text = _clean(text)
            last_y = y1
            if not text or re.fullmatch(r"QTY\.?|QUANTITY|ITEM|DESCRIPTION", text, re.I) or (spec and _SPEC_FOOTER.search(text)):
                continue
            if spec:
                kind = _spec_line(text, items, notes, state)
                if kind == "end":
                    break
                if kind == "name":
                    name = (name + " " + text.rstrip(":")).strip()[:160]
                    ml = re.fullmatch(r"(?:.*:\s*)?((?:[A-Z]{0,3}\d{1,4}[A-Z]{0,2}\s*(?:,|&|AND)?\s*)+)", text.upper())
                    if ml and re.search(r"\d", ml.group(1)):
                        tags += re.findall(r"[A-Z]{0,3}\d{1,4}[A-Z]{0,2}", ml.group(1))
                if kind != "item":
                    continue
            elif not items and text.endswith(":") and not _TAGS.match(text):
                # "Unit Entry Doors U1 (20 min.):" / "WORKROOM DOORS: 101D, 101E": what the set is for, not an item
                name = (name + " " + text.rstrip(":")).strip()[:160]
                ml = _MARK_LIST.search(text)
                if ml and re.search(r"\d", ml.group(1)) and re.search(r"\bDOORS?\b.*:\s*\S", text, re.I):
                    tags += re.findall(r"[A-Z]{0,3}\d{1,4}[A-Z]{0,2}", ml.group(1).upper())
                continue
            tm = _TAGS.match(text)
            if tm:
                tags += [t for t in re.split(r"[\s,&;/]+|\bAND\b", tm.group(1).upper()) if re.fullmatch(r"[A-Z]{0,3}\d{1,4}[A-Z]{0,2}", t)]
                continue
            if (len(text.split()) >= _NOTE_WORDS and not spec) or text.startswith(("*", "NOTE")):
                notes.append(text)
                continue
            qty, item = None, text
            mh, mt = _QTY_HEAD.match(text), _QTY_TAIL.match(text)
            # a legend box's quantities sit under its QTY header at the line's end ("2 PC ASTRAGAL  1"); elsewhere a
            # quantity leads ("1 each Passage Latch", "3.0 HINGE FBB179", "1 - 36\" PULL")
            if mt and qty_col:
                qty, item = int(mt.group(2)), mt.group(1)
            elif mh:
                q = float(mh.group(1))
                qty, item = (int(q) if q.is_integer() else q), mh.group(2)
            elif mt:
                qty, item = int(mt.group(2)), mt.group(1)
            items.append({"item": _clean(item).upper(), "qty": qty})
        if not items and not (spec and notes):
            continue            # a specification set may hold only a note ("all hardware by the door manufacturer")
        key = norm_set(hd["set"])
        out.append({"set": hd["set"], "key": key, "name": name.upper(), "items": items, "notes": notes, "tags": tags,
                    "sheet": sheet, "ref": f"hardware set {hd['set']}" + (f" ({number})" if number else f" ({sheet})")
                    + (" in the specification (08 71 00)" if spec else "")})
    return out


# ── the specification's hardware schedule (Section 08 71 00) ──────────────────────────────────────────────────────────
# Most commercial jobs print their sets in the specification, not on the drawings. Two layouts seen on real books:
#   "HARDWARE SET #1" / "Unit Entry Doors U1 (20 min.):" / "1 each Passage Latch Kwikset Halifax 154 HFL" (a multifamily
#   book), and "SET #1.0 – BEVERAGE WORKROOM DOORS: 101D, 101E" / "3.0 HINGE FBB179 NRP 45X45 26D BES" (a theater
#   renovation's addendum), or a table of quantity / unit / item / catalog number per line. Read by position like the
#   drawings' legends (read_page, spec=True): a quantity leads each item, a "...:" line under the heading says what the
#   set serves (and which doors, where it lists them).
_SPEC_SECTION = re.compile(r"\b08\s?71\s?00\b|\bDOOR\s+HARDWARE\b", re.I)
_SPEC_HEAD = re.compile(r"^\s*(?:(?:HW|HDW|HDWR|HARDWARE)\s+)?(?:SET|GROUP|HEADING)\s*(?:NO\.?|#)\s*:?\s*"
                        r"([0-9]{1,3}(?:\.[0-9]{1,2})?|[A-Z]{1,2}-?\d{1,3})\b\s*[-–—:.]?\s*(.*)$", re.I)
_SPEC_HEADS_ANY = re.compile(r"(?im)^\s*(?:(?:HW|HDW|HDWR|HARDWARE)\s+)?(?:SET|GROUP)\s*(?:NO\.?|#)\s*:?\s*\w")
_SPEC_FOOTER = re.compile(r"\b\d{6}\s*-\s*\d+\b|\b08\s?71\s?00\s*-\s*\d+|^\s*\d{6}\.\d{2}\s*$|ADDENDUM|BID SET|ISSUED FOR", re.I)
_MARK_LIST = re.compile(r"(?:DOORS?|OPENINGS?|TAGS?)?[^:]*:\s*((?:[A-Z]{0,3}\d{1,4}[A-Z]{0,2}\s*(?:,|&|AND|\s)\s*)*[A-Z]{0,3}\d{1,4}[A-Z]{0,2})\s*$", re.I)


def read(project_dir, sheets: list[str], numbers: dict | None = None) -> list[dict]:
    """Hardware sets on the given sheets plus any plan page whose text names hardware sets. The first reading of a set
    stands; a set printed again (a copy on a second schedule sheet) is not counted twice."""
    import pdfdoc
    import sheet_image
    import plan_index
    project_dir = Path(project_dir)
    source = project_dir / "source"
    numbers = numbers or {}
    plans = plan_index.plan_pdf_names(project_dir)
    seen: dict = {}
    order = list(dict.fromkeys(sheets))
    spec_sets: list[dict] = []
    for path in sorted(source.glob("*.pdf")):
        if plans and path.name not in plans or _book_page(path):
            # a book, or a lone 08 71 00 section uploaded with the drawings (a letter-size page naming door hardware)
            spec_sets += _spec_book_sets(path)
            continue
        try:
            import served_reading
            with pdfdoc.open_pdf(path) as doc:
                n = doc.page_count
            if True:
                for p in range(n):
                    key = path.name if p == 0 else f"{path.name}#{p + 1}"
                    if key in order:
                        continue
                    t = served_reading.plain_text(path, p) or ""
                    if _PAGE_HINT.search(t) or (len(re.findall(r"#\s?\d{1,3}\s+[A-Z]", t)) >= 3
                                                and len(re.findall(r"\bHINGES?\b", t, re.I)) >= 3):
                        order.append(key)       # "#1 GUEST ENTRY" / "3 HINGES": a hotel's sets with no hardware title
        except Exception:   # noqa: BLE001 - an unreadable file adds no sets
            continue
    for key in order:
        fname, page_no = sheet_image._parse_key(key)
        try:
            import served_reading
            with pdfdoc.open_pdf(source / Path(fname).name) as doc:
                page = doc[page_no]
                W, H = page.rect.width, page.rect.height
            words = [(w["bbox"][0] * W, w["bbox"][1] * H, w["bbox"][2] * W, w["bbox"][3] * H, w["text"])
                     for w in served_reading.native_words(source / Path(fname).name, page_no)]
        except Exception:   # noqa: BLE001
            continue
        for s in read_page(words, W, H, key, numbers.get(key, "")):
            seen.setdefault(s["key"], s)
        if len(seen) >= MAX_SETS:
            break
    if not plans:
        # no project record to tell the books from the drawings: a PDF with no set on its drawings may be the book
        for path in sorted(source.glob("*.pdf")):
            spec_sets += _spec_book_sets(path)
    spec_seen: dict = {}
    dups = []
    for s in spec_sets:
        if s["key"] in spec_seen:
            # the book prints one set number twice with other contents (a multifamily book's two "CH7"): the first is
            # the set, the second is listed with it and flagged, never silently dropped
            dups.append({**s, "key": f"{s['key']}#{sum(1 for d in dups if d['duplicate_of'] == s['key']) + 2}",
                         "duplicate_of": s["key"]})
            continue
        spec_seen[s["key"]] = s
        seen.setdefault(s["key"], s)     # the drawings' own printing of a set stands over the book's
    return list(seen.values()) + dups


SPEC_PAGES_MAX = 2500       # pages of one book scanned for its hardware section
BOOK_PAGE_PT = 1224         # a page no larger than 11x17 on its long side, naming door hardware, is a specification's


def _book_page(path: Path) -> bool:
    import pdfdoc
    import served_reading
    try:
        with pdfdoc.open_pdf(path) as doc:
            page = doc[0]
            small = max(page.rect.width, page.rect.height) <= BOOK_PAGE_PT
        return small and bool(_SPEC_SECTION.search(served_reading.lines_text(path, 0) or ""))
    except Exception:   # noqa: BLE001 - unreadable: not a book
        return False


SPEC_FETCH_WORKERS = 8      # page reads asked of the Plan Indexer at once (each is one query, about 1.7 s on a big book)


def _book_pages_with_hardware(path: Path) -> list[int] | None:
    """0-based pages of a specification book that may hold its door hardware section, from the book's published spec
    generation (stored locally: no Plan Indexer query): the 08 71 00 / DOOR HARDWARE sections of its directory and every
    page whose text names door hardware. None when the book has no published generation here."""
    try:
        import store
        from specifications import crossref, storage
        project_id = path.parent.parent.name
        if not store.is_safe_id(project_id) or store.get_project(project_id) is None:
            return None
        sha = next((r["sha256"] for r in storage.source_entries(project_id) if r.get("name") == path.name), None) \
            or storage.file_hash(path)
        generation = storage.load(project_id, sha)
    except Exception:   # noqa: BLE001 - no generation to go by: the book is scanned page by page
        return None
    if generation is None:
        return None
    pages: set[int] = set()
    for row in crossref._build_directory(generation)["sections"]:
        if (crossref.compact(row.get("number")).startswith("087100") or _SPEC_SECTION.search(row.get("title") or "")) \
                and row.get("first_page"):
            pages.update(range(int(row["first_page"]) - 1, int(row.get("last_page") or row["first_page"])))
    text: dict[int, list[str]] = {}
    for block in generation.blocks:
        for cite in block.citations[:1]:
            text.setdefault(cite.page_ordinal - 1, []).append(block.text_raw)
    pages.update(p for p, parts in text.items() if _SPEC_SECTION.search(" ".join(parts)))
    return sorted(pages)


def _prefetched(fetch, pages: list[int], workers: int = SPEC_FETCH_WORKERS):
    """``(page, fetch(page))`` in page order, with the next pages already being asked for (a window of ``workers``):
    a scan that stops early asks for at most a window more. The Plan Indexer answers one page a query; asking for a
    597-page book one page at a time took about 17 minutes of the first doors takeoff (platform e2e 2026-11-24, O1)."""
    from concurrent.futures import ThreadPoolExecutor
    with ThreadPoolExecutor(max_workers=max(1, workers), thread_name_prefix="spec-pages") as pool:
        pending = {}
        ahead = iter(pages)

        def top_up():
            while len(pending) < workers:
                p = next(ahead, None)
                if p is None:
                    return
                pending[p] = pool.submit(fetch, p)
        top_up()
        for p in pages:
            if p not in pending:
                top_up()
            future = pending.pop(p)
            top_up()
            yield p, future.result()
        for future in pending.values():
            future.cancel()


def _spec_book_sets(path: Path) -> list[dict]:
    """The hardware sets a specification book (or a lone 08 71 00 section) prints. The section's pages are read as one
    column, each page stacked under the last, so a set that runs onto the next page keeps its items (a multifamily book's
    CA7: its hold-opens, panic devices and closers on the following page). Only the pages that can hold the section are
    read (the book's published spec generation says which), several at a time."""
    import pdfdoc
    import served_reading
    words, pages, W, Htot = [], [], 0.0, 0.0
    try:
        with pdfdoc.open_pdf(path) as doc:
            count = min(doc.page_count, SPEC_PAGES_MAX)
            sizes = [(doc[p].rect.width, doc[p].rect.height) for p in range(count)]
        hint = _book_pages_with_hardware(path)
        if hint is None:
            scan = list(range(count))
        elif not hint:
            return []            # the book's own text names no door hardware section
        else:                    # the section's pages, and two past it for a set that runs over
            scan = list(range(max(0, hint[0] - 1), min(count, hint[-1] + 3)))

        def text(p):
            return served_reading.lines_text(path, p) or ""
        for p, t in _prefetched(text, scan):
            if not (_SPEC_HEADS_ANY.search(t) and (pages or _SPEC_SECTION.search(t))):
                if pages and not _SPEC_SECTION.search(t):
                    break           # past the hardware section
                continue
            pages.append(p)
        for p, page_words in _prefetched(lambda q: served_reading.native_words(path, q), pages):
            pw, ph = sizes[p]
            W = max(W, pw)
            for w in page_words:
                b = w["bbox"]
                words.append((b[0] * pw, b[1] * ph + Htot, b[2] * pw, b[3] * ph + Htot, w["text"]))
            Htot += ph
    except Exception:   # noqa: BLE001 - an unreadable book adds no sets
        return []
    if not pages:
        return []
    key = path.name if pages[0] == 0 else f"{path.name}#{pages[0] + 1}"
    return read_page(words, W, Htot, key, f"{path.name} p{pages[0] + 1}", spec=True)


def bill(sets: list[dict], doors_per_set: dict, set_of_door: dict | None = None) -> dict:
    """What the job's hardware comes to: each set with the doors on it and each item's total, the items over all sets, and
    what does not line up. ``doors_per_set``: {schedule set value: doors}; ``set_of_door``: {door mark: schedule set value}.

    -> {"sets": [...], "items": [{item, total, doors_unstated, sets}], "missing": [set], "unused": [set],
        "tag_conflicts": [{mark, listed_in, scheduled}], "source": ...}"""
    by_key = {s["key"]: s for s in sets if not s.get("duplicate_of")}
    per = Counter()
    for v, n in doors_per_set.items():
        per[norm_set(v)] += n
    out_sets, totals = [], defaultdict(lambda: {"total": 0, "doors_unstated": 0, "sets": []})
    for key, n in sorted(per.items(), key=lambda kv: (len(kv[0]), kv[0])):
        s = by_key.get(key)
        if not s:
            continue
        items = []
        for it in s["items"]:
            t = totals[it["item"]]
            t["sets"].append(s["set"])
            if it["qty"] is None:
                t["doors_unstated"] += n
                items.append({**it, "doors": n, "total": None})
            else:
                t["total"] += it["qty"] * n
                items.append({**it, "doors": n, "total": it["qty"] * n})
        out_sets.append({"set": s["set"], "name": s["name"], "doors": n, "items": items, "notes": s["notes"], "ref": s["ref"]})
    conflicts = []
    if set_of_door:
        for s in sets:
            for mark in s["tags"]:
                have = set_of_door.get(mark)
                if have is not None and norm_set(have) != s["key"]:
                    conflicts.append({"mark": mark, "listed_in": s["set"], "scheduled": have})
                elif have is None and set_of_door:
                    conflicts.append({"mark": mark, "listed_in": s["set"], "scheduled": None})
    items = [{"item": k, "total": v["total"] if v["total"] else None, "doors_unstated": v["doors_unstated"],
              "sets": list(dict.fromkeys(v["sets"]))} for k, v in totals.items()]
    items.sort(key=lambda r: (-(r["total"] or 0), -r["doors_unstated"], r["item"]))
    # every set the documents print, used by the schedule or not: a type schedule with no hardware column (a multifamily
    # set whose 21 sets live in its specification) still owes the estimator what each set holds
    printed = [{"set": s["set"], "name": s["name"], "items": s["items"], "notes": s["notes"], "tags": s["tags"],
                "ref": s["ref"], "doors": per.get(s["key"], 0), **({"duplicate_of": s["duplicate_of"]} if s.get("duplicate_of") else {})}
               for s in sets]
    return {"sets": out_sets, "items": items, "printed": printed,
            "duplicate_set_numbers": sorted({s["duplicate_of"] for s in sets if s.get("duplicate_of")}),
            "missing": sorted((k for k in per if k not in by_key), key=lambda k: (len(k), k)),
            "unused": sorted((s["set"] for s in sets if s["key"] not in per and not s.get("duplicate_of")), key=lambda k: (len(k), k)),
            "tag_conflicts": conflicts,
            "source": "drawings" if sets else "none on the drawings (the hardware specification, 08 71 00, is not read here)"}
