"""Printed scales applied by themselves, when the sheet leaves no doubt (owner 2026-12-05: "the most automated version
will be the best ... the most reliable": a sheet with a clear printed scale never stops anyone, and no wrong scale is
ever applied).

decide() reads one sheet's printed scale notes, the view titles they sit under, and the dimension strings drawn on it,
and answers one of:

  apply  one plan scale, unambiguous, and either
           - two independent signals agree: the printed note plus the drawing's own dimension strings measured at it
             (signals = 2), or
           - one signal only, the sheet prints ONE scale and nothing contradicts it (single_source: the card says so);
  ask    the sheet is ambiguous: several plan scales (AS NOTED with differently scaled views), the dimensions measure a
         different scale than the note says, NOT TO SCALE, or no printed scale at all; ``choices`` are the views found;
  keep   the sheet already has a scale a person (or the agent) set: never replaced.

Nothing here calls a model: the printed text is the free reader's (os_reading) or the Plan Indexer's served lines, and the
dimension check reads the sheet's own vector linework (pdfdoc.get_drawings, free geometry). ensure() applies an
``apply`` decision through main._set_sheet_scale with origin via "auto_printed" (actor "assistant", confirmed), which a
person's own pick or calibration replaces like any other scale.
"""
from __future__ import annotations

import logging
import math
import re
from pathlib import Path

log = logging.getLogger(__name__)

VIA = "auto_printed"
ORIGIN_SAID = "auto (printed)"

AS_NOTED = re.compile(r"\bAS\s+(NOTED|SHOWN|INDICATED)\b", re.I)
NOT_TO_SCALE = re.compile(r"\bNOT\s+TO\s+SCALE\b|(?<![A-Za-z])N\.?\s?T\.?\s?S\.?(?![A-Za-z])", re.I)
# a note that names a plan in a sentence ("DEEPEN FTG LOCALLY AS PER PLAN"), not a plan view's title
NOTE_WORDS = re.compile(r"\b(PER|SEE|REFER|ON|FOR|WHERE|UNLESS|BY)\b", re.I)
# a dimension string: 12'-6", 12' - 6 1/2", 3'-0"; never a scale note (those carry "=")
FT_IN = re.compile(r"(?<![\d/.'\"])(\d{1,3})\s*['’′]\s*-?\s*(\d{1,2})(?:\s*-?\s*(\d{1,2})/(\d{1,2}))?\s*[\"”″]")

# the dimension vote: a dimension string is measured at a scale when two stops on its line (extension lines, ticks,
# the dimension line's own ends) lie its length apart, within this tolerance, with the string between them
DIM_TOL_REL = 0.012
DIM_TOL_PT = 0.8
DIM_MIN_FT = 2.0            # 1'-6" and shorter: the stops of a short string match too many scales by chance
DIM_MAX = 400               # strings read per sheet
DIM_LINE_MIN = 6.0          # points: shorter is a glyph stroke or a tick
VOTE_MIN = 5                # dimension strings that must measure the winning scale
VOTE_SHARE = 0.15           # ... and at least this share of those read
VOTE_MARGIN = 3.0           # ... and this many times the runner-up's count


# ── reading one sheet ───────────────────────────────────────────────────────────────────────────────────────────────
def _source(project_id: str, sheet_id: str) -> tuple[Path, int]:
    import store
    from canvas_export import _parse_key
    fname, page_no = _parse_key(sheet_id)
    return store.PROJECTS_DIR / project_id / "source" / Path(fname).name, page_no


def page_lines(project_id: str, sheet_id: str) -> tuple[list[dict], float, float]:
    """The sheet's printed text lines [{text, bbox (page fractions, the page as shown)}] and the shown page's size in
    points. The free reader's lines when it answers for this project, else the Plan Indexer's served lines."""
    import os_reading
    if os_reading.use(project_id):
        p = os_reading.page(project_id, sheet_id)
        if not p:
            return [], 0.0, 0.0
        return os_reading._page_lines(p), float(p.get("width_pt") or p["width_px"] / 2), float(p.get("height_pt") or p["height_px"] / 2)
    import pdfdoc
    import served_reading
    path, page_no = _source(project_id, sheet_id)
    with pdfdoc.open_pdf(path) as doc:
        page = doc[page_no]
        m = page.rotation_matrix
        W, H = float(page.rect.width), float(page.rect.height)
    out = []
    for ln, text in served_reading.line_texts(path, page_no):
        r = pdfdoc.Rect(ln["bbox"]) * m
        r.normalize()
        out.append({"text": str(text), "bbox": [r.x0 / W, r.y0 / H, r.x1 / W, r.y1 / H]})
    return out, W, H


def segments(path: Path, page_no: int) -> tuple[list[tuple], float, float]:
    """The sheet's straight line segments in points, the page as shown: [(x0, y0, x1, y1)]. Free geometry."""
    import pdfdoc
    out = []
    with pdfdoc.open_pdf(path) as doc:
        page = doc[page_no]
        W, H = float(page.rect.width), float(page.rect.height)
        rm = page.rotation_matrix if page.rotation else None
        for d in page.get_drawings(styles=False) or []:
            for it in d.get("items") or []:
                if not it or it[0] != "l":
                    continue
                a, b = it[1], it[2]
                if rm is not None:
                    a, b = a * rm, b * rm
                out.append((float(a.x), float(a.y), float(b.x), float(b.y)))
            for it in d.get("items") or []:
                if it and it[0] == "re":          # a rectangle's four sides
                    r = it[1]
                    if rm is not None:
                        r = pdfdoc.Rect(r) * rm
                        r.normalize()
                    out += [(r.x0, r.y0, r.x1, r.y0), (r.x0, r.y1, r.x1, r.y1), (r.x0, r.y0, r.x0, r.y1), (r.x1, r.y0, r.x1, r.y1)]
    return out, W, H


# ── the printed notes and the views they belong to ─────────────────────────────────────────────────────────────────
def notes(lines: list[dict]) -> list[dict]:
    """Every standard scale note [{label, title, plan, bbox}]: ``title`` is the view title it belongs to (the nearest
    title just above it, or on its own line), ``plan`` whether that title names a plan view (not a detail, section,
    elevation, enlarged or key plan)."""
    import scale_labels
    titles = [ln for ln in lines if scale_labels.is_view_title(ln["text"])]
    out = []
    for ln in lines:
        for label in scale_labels.scales_in(ln["text"]):
            if label not in scale_labels.SCALES:
                continue                      # a metric ratio: the dimension check measures feet and inches only
            bx = ln["bbox"]
            near = ln if scale_labels.is_view_title(ln["text"]) else None
            if near is None:
                best = None
                for t in titles:
                    tb = t["bbox"]
                    dy = bx[1] - tb[3]
                    overlap = min(bx[2], tb[2]) - max(bx[0], tb[0])
                    if -0.005 <= dy <= 0.04 and overlap > -0.02 and (best is None or dy < best[0]):
                        best = (dy, t)
                near = best[1] if best else None
            title = re.sub(r"\s+", " ", near["text"]).strip() if near is not None else ""
            if near is ln:
                title = re.split(r"\bSCALE\b|\d+/?\d*\s*[\"”]\s*=", title, flags=re.I)[0].strip(" :-") or title
            plan = (bool(title) and bool(scale_labels.PLAN_TITLE.search(title)) and not scale_labels.NOT_PLAN.search(title)
                    and not NOTE_WORDS.search(title))
            tb = near["bbox"] if near is not None else bx
            out.append({"label": label, "title": title, "plan": plan, "bbox": bx,
                        "anchor": [min(bx[0], tb[0]), min(bx[1], tb[1]), max(bx[2], tb[2]), max(bx[3], tb[3])]})
    return out


# ── each view's own region ──────────────────────────────────────────────────────────────────────────────────────────
VIEW_MIN = 0.03          # a view box narrower or shorter than this (page fraction) is not a view: ask
ROW_TOL = 0.03           # titles whose bottoms are this close sit on one row of views


def view_boxes(found: list[dict], segs: list[tuple], W: float, H: float) -> list[dict] | None:
    """Each scaled view's region on the page [{label, title, bounds_norm}], or None when the sheet cannot be cut into
    views with no doubt. A view's title sits under its drawing (the usual layout), so a view's cell runs from its title
    up to the title above it, and from its title's left edge to the next title on its row; inside the cell the box is
    the drawing actually there (its line work and the title). Boxes that would overlap, a note with no title, or a cell
    with no drawing -> None (the person draws the box: the Scale menu's viewport tool)."""
    vs = []
    for n in found:
        a = n.get("anchor") or n["bbox"]
        if any(abs(a[0] - u["a"][0]) < 0.01 and abs(a[3] - u["a"][3]) < 0.01 for u in vs):
            return None                       # two notes in one place: cannot tell the views apart
        vs.append({"label": n["label"], "title": n.get("title") or "", "a": a})
    if len(vs) < 2 or not W or not H:
        return None
    norm = [(x0 / W, y0 / H, x1 / W, y1 / H) for x0, y0, x1, y1 in segs]
    longv = [s for s in norm if abs(s[0] - s[2]) < 0.002 and abs(s[1] - s[3]) > 0.6]
    longh = [s for s in norm if abs(s[1] - s[3]) < 0.002 and abs(s[0] - s[2]) > 0.6]
    right = min([s[0] for s in longv if s[0] > max(v["a"][2] for v in vs) + 0.005] or [1.0])
    top = max([s[1] for s in longh if s[1] < min(v["a"][1] for v in vs) - 0.02] or [0.0])
    out = []
    left = max([s[0] for s in longv if s[0] < min(v["a"][0] for v in vs) - 0.02] or [0.0])
    for v in vs:
        bottom = v["a"][3] + 0.005
        row = [u for u in vs if u is not v and abs(u["a"][3] - v["a"][3]) <= ROW_TOL]
        # a view's cell starts just left of its title (its number bubble), or at the frame when it is first on its row
        x0 = v["a"][0] - 0.02 if any(u["a"][0] < v["a"][0] for u in row) else left
        x1 = min([u["a"][0] - 0.02 for u in row if u["a"][0] > v["a"][0]] or [right])
        above = [u for u in vs if u is not v and u["a"][3] < v["a"][1] - 0.005 and u["a"][0] < x1 and u["a"][2] > x0]
        y0 = max([u["a"][3] + 0.005 for u in above] or [top])
        inner = [s for s in norm if max(abs(s[0] - s[2]), abs(s[1] - s[3])) < 0.5
                 and x0 <= (s[0] + s[2]) / 2 <= x1 and y0 <= (s[1] + s[3]) / 2 <= bottom]
        if len(inner) < 20:
            return None                       # no drawing above the title: not a view this can box
        # the drawing in the cell, kept inside the cell
        bx = [max(x0, min([min(s[0], s[2]) for s in inner] + [v["a"][0]]) - 0.004),
              max(y0, min([min(s[1], s[3]) for s in inner]) - 0.004),
              min(x1, max([max(s[0], s[2]) for s in inner] + [v["a"][2]]) + 0.004),
              min(bottom, max([max(s[1], s[3]) for s in inner] + [v["a"][3]]) + 0.004)]
        if bx[2] - bx[0] < VIEW_MIN or bx[3] - bx[1] < VIEW_MIN:
            return None
        out.append({"label": v["label"], "title": v["title"], "bounds_norm": [round(c, 5) for c in bx]})
    for i, a in enumerate(out):
        for b in out[i + 1:]:
            A, B = a["bounds_norm"], b["bounds_norm"]
            if A[0] < B[2] and B[0] < A[2] and A[1] < B[3] and B[1] < A[3]:
                return None                   # two views' boxes overlap: which scale a point is at is not certain
    return out


# ── the dimension strings, measured ─────────────────────────────────────────────────────────────────────────────────
def _feet(m) -> float:
    ft, inch = int(m.group(1)), int(m.group(2))
    frac = int(m.group(3)) / int(m.group(4)) if m.group(3) and m.group(4) and int(m.group(4)) else 0.0
    return ft + (inch + frac) / 12.0


def dimension_strings(lines: list[dict], W: float, H: float) -> list[dict]:
    """[{feet, box (points), horizontal}] for each line that is one dimension string (a note with a dimension in its
    sentence is not one)."""
    out = []
    for ln in lines:
        t = ln["text"].strip()
        if "=" in t or len(t) > 18:
            continue
        ms = list(FT_IN.finditer(t))
        if len(ms) != 1:
            continue
        f = _feet(ms[0])
        if f < DIM_MIN_FT or f > 400:
            continue
        b = ln["bbox"]
        box = (b[0] * W, b[1] * H, b[2] * W, b[3] * H)
        w, h = box[2] - box[0], box[3] - box[1]
        out.append({"feet": f, "box": box, "horizontal": w >= h})
        if len(out) >= DIM_MAX:
            break
    return out


class _Grid:
    """Segments bucketed by position for the stops near one string."""

    def __init__(self, segs: list[tuple], cell: float = 48.0):
        self.cell, self.cells = cell, {}
        for s in segs:
            x0, y0, x1, y1 = s
            for gx in range(int(min(x0, x1) // cell), int(max(x0, x1) // cell) + 1):
                for gy in range(int(min(y0, y1) // cell), int(max(y0, y1) // cell) + 1):
                    self.cells.setdefault((gx, gy), []).append(s)

    def near(self, x0, y0, x1, y1):
        c = self.cell
        seen, out = set(), []
        for gx in range(int(x0 // c), int(x1 // c) + 1):
            for gy in range(int(y0 // c), int(y1 // c) + 1):
                for s in self.cells.get((gx, gy), ()):
                    if id(s) not in seen:
                        seen.add(id(s))
                        out.append(s)
        return out


def _lengths(grid: _Grid, d: dict) -> list[float]:
    """The lengths of the dimension lines a string may label: segments along its axis, in the band just beside it, that
    run under (or over) its centre. A stroked string's own glyph strokes are shorter than DIM_LINE_MIN and left out."""
    x0, y0, x1, y1 = d["box"]
    if not d["horizontal"]:
        x0, y0, x1, y1 = y0, x0, y1, x1
    th = max(y1 - y0, 2.0)
    band = (y0 - 1.5 * th, y1 + 1.5 * th)
    cx = (x0 + x1) / 2
    reach = 2000.0
    q = (x0 - 8, band[0], x1 + 8, band[1]) if d["horizontal"] else (band[0], x0 - 8, band[1], x1 + 8)
    rows: dict[float, list] = {}
    for s in grid.near(*q):
        ax0, ay0, ax1, ay1 = s if d["horizontal"] else (s[1], s[0], s[3], s[2])
        if abs(ay1 - ay0) > 0.3 or not (band[0] <= ay0 <= band[1]):
            continue
        rows.setdefault(round(ay0 * 2) / 2, []).append((min(ax0, ax1), max(ax0, ax1)))
    out = []
    gap = (x1 - x0) + 8.0          # a dimension line broken around its own string
    for pieces in rows.values():
        pieces.sort()
        runs = [list(pieces[0])]
        for lo, hi in pieces[1:]:
            if lo <= runs[-1][1] + gap:
                runs[-1][1] = max(runs[-1][1], hi)
            else:
                runs.append([lo, hi])
        for lo, hi in pieces + [tuple(r) for r in runs if r not in pieces]:
            if hi - lo >= DIM_LINE_MIN and lo - 2 <= cx <= hi + 2 and hi - lo <= reach:
                out.append(hi - lo)
    return out


def dimension_vote(lines: list[dict], segs: list[tuple], W: float, H: float, candidates: list[str] | None = None) -> dict:
    """How many dimension strings each standard architectural scale measures: {"counts": {label: n}, "read": n,
    "winner": label | None, "agree": "29 of 50 dimension lines agree"}. A string is measured at a scale when a dimension
    line beside it is its length at that scale (DIM_TOL_REL). A winner needs VOTE_MIN strings, VOTE_SHARE of those read
    and VOTE_MARGIN times the runner-up."""
    import scale_labels
    labels = candidates or [lab for _inch, lab in scale_labels.ARCH]
    dims = dimension_strings(lines, W, H)
    counts = {lab: 0 for lab in labels}
    if not dims or not segs:
        return {"counts": counts, "read": 0, "winner": None}
    grid = _Grid(segs)
    fpp = {lab: scale_labels.SCALES[lab] for lab in labels}     # feet per point
    read = 0
    for d in dims:
        lens = _lengths(grid, d)
        if not lens:
            continue
        read += 1
        for lab, f in fpp.items():
            L = d["feet"] / f
            tol = max(DIM_TOL_PT, DIM_TOL_REL * L)
            counts[lab] += any(abs(x - L) <= tol for x in lens)
    ranked = sorted(counts.items(), key=lambda kv: -kv[1])
    top, n = ranked[0]
    second = ranked[1][1] if len(ranked) > 1 else 0
    winner = top if n >= VOTE_MIN and n >= VOTE_SHARE * read and n >= VOTE_MARGIN * max(second, 0.34) else None
    return {"counts": counts, "read": read, "winner": winner,
            **({"agree": f"{n} of {read} dimension lines agree"} if winner else {})}


# ── the decision ────────────────────────────────────────────────────────────────────────────────────────────────────
def decide_from(lines: list[dict], segs: list[tuple] | None, W: float, H: float, indexer_read: dict | None = None) -> dict:
    """The decision for one sheet from its lines and segments (pure: the tests and the accuracy run call it)."""
    import scale_labels
    found = notes(lines)
    labels = list(dict.fromkeys(n["label"] for n in found))
    texts = " ".join(ln["text"] for ln in lines)
    as_noted = bool(AS_NOTED.search(texts))
    plan_labels = list(dict.fromkeys(n["label"] for n in found if n["plan"]))

    def views(rows):
        seen, out = set(), []
        for n in rows:
            key = (n["label"], n["title"])
            if key not in seen:
                seen.add(key)
                out.append({"label": n["label"], "title": n["title"]})
        return out

    choices = views(sorted(found, key=lambda n: (not n["plan"], n["label"])))
    if not labels:
        nts = bool(NOT_TO_SCALE.search(texts))
        return {"decision": "ask", "reason": "nts" if nts else "none", "choices": [],
                "why": "marked NOT TO SCALE" if nts else "no printed scale"}
    if len(labels) > 1:
        # several scales on one sheet (a plan at 1/8", an enlarged plan at 1/4", details at 1-1/2"): never one value for
        # the whole sheet. Each view keeps its own printed scale in its own box; a person confirms the boxes in one click
        # (owner 2026-12-05). Unboxable -> the person picks per view.
        boxes = view_boxes(found, segs, W, H) if segs is not None else None
        why = (f"{len(labels)} scales printed on one sheet" + (" (AS NOTED)" if as_noted else ""))
        if boxes:
            return {"decision": "ask", "reason": "views", "choices": choices, "views": boxes,
                    "why": why + f"; {len(boxes)} views boxed, each at its own scale"}
        return {"decision": "ask", "reason": "several", "choices": choices, "why": why + "; views not boxed"}
    # the candidate: the sheet's only scale
    if len(plan_labels) == 1:
        label = plan_labels[0]
        title = next(n["title"] for n in found if n["plan"] and n["label"] == label)
    elif not plan_labels and len(labels) == 1:
        label, title = labels[0], next((n["title"] for n in found if n["title"]), "")
    elif segs is not None and not plan_labels:
        # several scales and no plan title: the one the dimensions measure, when it is printed here (a plan at 1/8" with
        # a 1/2" detail beside it, its title not read as one)
        vote = dimension_vote(lines, segs, W, H)
        if vote.get("winner") not in labels:
            return {"decision": "ask", "reason": "several", "choices": choices, "vote": vote,
                    "why": f"{len(labels)} scales printed and none under a plan title" + (" (AS NOTED)" if as_noted else "")}
        label, title = vote["winner"], next((n["title"] for n in found if n["label"] == vote["winner"] and n["title"]), "")
    else:
        return {"decision": "ask", "reason": "several", "choices": choices,
                "why": (f"{len(plan_labels)} plan views at different scales" if len(plan_labels) > 1 else
                        f"{len(labels)} scales printed and none under a plan title") + (" (AS NOTED)" if as_noted else "")}
    single_scale = len(labels) == 1
    vote = dimension_vote(lines, segs or [], W, H) if segs is not None else {"winner": None, "read": 0, "counts": {}}
    signals = ["printed note"]
    agree = ""
    if vote.get("winner"):
        if vote["winner"] != label:
            return {"decision": "ask", "reason": "conflict", "choices": choices + [{"label": vote["winner"], "title": "measured from the dimensions"}],
                    "why": f"the note says {label} but the dimensions measure {vote['winner']}", "vote": vote}
        signals.append("dimension strings")
        agree = vote.get("agree", "")
    if indexer_read and indexer_read.get("verified") and indexer_read.get("label") == label and len(signals) == 1:
        signals.append("the Plan Indexer's dimension check")
    if indexer_read and indexer_read.get("verified") and indexer_read.get("label") not in (None, label):
        return {"decision": "ask", "reason": "conflict", "choices": choices,
                "why": f"the note says {label} but the Plan Indexer measured {indexer_read.get('label')}"}
    if len(signals) < 2 and not (single_scale and any(n["plan"] for n in found)):
        # one signal and the sheet prints other scales too: not sure enough to apply by itself
        return {"decision": "ask", "reason": "unchecked", "choices": choices,
                "why": f"{len(labels)} scales printed; {label} under the plan title, but no dimension string confirms it"}
    upp = scale_labels.label_upp(label)
    return {"decision": "apply", "label": label, "units_per_px": upp, "title": title, "as_noted": as_noted,
            "signals": signals, "single_source": len(signals) < 2, "agree": agree, "choices": choices,
            "why": ("read from the view title " + repr(title) if title else "the sheet's only printed scale")
                   + (f"; {agree}" if agree else "; single source (no dimension string checked it)" if len(signals) < 2 else
                      f"; checked by {signals[1]}")}


def decide(project_id: str, sheet_id: str) -> dict:
    """decide_from for a sheet of the project. Never raises: a sheet that cannot be read asks."""
    try:
        lines, W, H = page_lines(project_id, sheet_id)
    except Exception:  # noqa: BLE001 - unread: ask
        log.debug("auto scale: lines unread for %s %s", project_id, sheet_id, exc_info=True)
        return {"decision": "ask", "reason": "unread", "choices": [], "why": "the sheet's text could not be read"}
    segs = None
    if any(scale_labels_in(ln["text"]) for ln in lines):
        try:
            path, page_no = _source(project_id, sheet_id)
            segs, _w, _h = segments(path, page_no)
        except Exception:  # noqa: BLE001 - no geometry: one signal only
            log.debug("auto scale: drawings unread for %s %s", project_id, sheet_id, exc_info=True)
    read = None
    try:
        import scale_reads
        _found, read = scale_reads.lookup(project_id, sheet_id)
    except Exception:  # noqa: BLE001
        read = None
    return decide_from(lines, segs, W, H, read if isinstance(read, dict) and not read.get("ai") else None)


def scale_labels_in(text: str) -> list[str]:
    import scale_labels
    return scale_labels.scales_in(text)


def said(label: str, sheet: str, d: dict) -> str:
    """The card's line: 'Scale 3/32" = 1'-0" read from A-101C's view title (FIRST FLOOR PLAN), 12 of 14 dimension lines
    agree'."""
    where = f"{sheet}'s view title ({d['title']})" if d.get("title") else f"{sheet}'s scale note"
    tail = f", {d['agree']}" if d.get("agree") else (", single source: no dimension string checked it" if d.get("single_source") else "")
    return f"Scale {label} read from {where}{tail}"


def _origin_of(entry: dict | None) -> dict:
    o = (entry or {}).get("scale_origin")
    return o if isinstance(o, dict) else {}


def ensure(project_id: str, sheet_id: str, *, sheet_label: str = "") -> dict | None:
    """Apply the printed scale to a sheet with none confirmed when decide() says apply. Returns {sheet_id, label,
    units_per_px, confirmed, auto, said, ...} when applied, None otherwise. A confirmed scale (a person's, the agent's,
    an earlier auto one) is never overwritten; an unconfirmed one the Assistant set from the same printed note is
    upgraded."""
    import main
    sid = sheet_id.removesuffix("#1")
    with main.project_write_lock(project_id), main._ANN_LOCK:
        cur = next((x for x in main._read_annotations(project_id).get("sheets") or []
                    if isinstance(x, dict) and x.get("sheet_id") in (sid, sid + "#1")), None)
    if cur and cur.get("units_per_px"):
        o = _origin_of(cur)
        if o.get("confirmed", True) is not False:
            return None                       # confirmed (or a person's calibration): kept
        if o.get("actor") not in ("assistant", "agent"):
            return None
    d = decide(project_id, sheet_id)
    if d.get("decision") != "apply":
        return None
    if cur and cur.get("units_per_px") and _origin_of(cur).get("selected_label") not in (None, d["label"]):
        return None                           # an unconfirmed scale of another value: the person's one click decides
    sheet = sheet_label or main._sheet_said_label(project_id, sid)
    origin = {"selected_label": d["label"], "units_per_px": d["units_per_px"], "actor": "assistant", "via": VIA,
              "confirmed": True, "auto": True, "printed": True, "origin": ORIGIN_SAID,
              "auto_read": {"sheet": sheet, "view_title": d.get("title") or "", "signals": d.get("signals") or [],
                            "single_source": bool(d.get("single_source")), "why": d.get("why") or ""}}
    entry, _rev = main._set_sheet_scale(project_id, sid, d["units_per_px"], origin)
    return {"sheet_id": entry["sheet_id"], "label": d["label"], "units_per_px": d["units_per_px"], "confirmed": True,
            "printed": True, "confirmed_by": "assistant", "auto": True, "origin": ORIGIN_SAID,
            "view_title": d.get("title") or "", "single_source": bool(d.get("single_source")),
            "signals": d.get("signals") or [], "why": d.get("why") or "", "said": said(d["label"], sheet, d),
            "source": VIA}


def apply_views(project_id: str, sheet_id: str, views: list[dict], *, sheet_label: str = "") -> dict | None:
    """A person's one click on a sheet with several scaled views: each view's own printed scale in its own box
    (calibration_regions, confirmed by that click), so a measurement inside the enlarged plan uses the enlarged plan's
    scale and one in a detail the detail's; a point outside every box has no scale (the measurement is refused, never
    guessed). The sheet's own value is the largest view's, for the whole-sheet tools that leave the boxes out. A sheet
    that already has a confirmed scale or boxes is never touched."""
    import main
    import re as _re
    import scale_labels
    sid = sheet_id.removesuffix("#1")
    rows = []
    for i, v in enumerate(views):
        slug = _re.sub(r"[^a-zA-Z0-9]+", "-", v.get("title") or "view").strip("-")[:40] or "view"
        rows.append({"schema_version": "opentakeoff.calibration_region.v1", "id": f"auto-{i + 1}-{slug}",
                     "bounds_norm": list(v["bounds_norm"]), "units_per_px": scale_labels.label_upp(v["label"]),
                     "confirmed": True, "label": v["label"], "title": v.get("title") or ""})
    from agent_runtime.calibration import regions_supported
    plain = [{k: r[k] for k in ("schema_version", "id", "bounds_norm", "units_per_px", "confirmed")} for r in rows]
    if not regions_supported(plain):
        return None
    main_view = max(views, key=lambda v: (v["bounds_norm"][2] - v["bounds_norm"][0]) * (v["bounds_norm"][3] - v["bounds_norm"][1]))
    sheet = sheet_label or main._sheet_said_label(project_id, sid)
    with main.project_write_lock(project_id), main._ANN_LOCK:
        ann = main._read_annotations(project_id)
        entry = next((x for x in ann.setdefault("sheets", []) if isinstance(x, dict) and x.get("sheet_id") in (sid, sid + "#1")), None)
        if entry is not None and (entry.get("calibration_regions") or entry.get("calibration_axes")
                                  or (entry.get("units_per_px") and _origin_of(entry).get("confirmed", True) is not False)):
            return None
        if entry is None:
            entry = {"sheet_id": sid}
            ann["sheets"].append(entry)
        upp = scale_labels.label_upp(main_view["label"])
        entry["units_per_px"] = upp
        entry["calibration_regions"] = plain
        entry["scale_origin"] = {"selected_label": main_view["label"], "units_per_px": upp, "actor": "user", "via": VIA,
                                 "confirmed": True, "auto": True, "printed": True, "origin": ORIGIN_SAID,
                                 "views": [{k: r[k] for k in ("id", "label", "title", "bounds_norm")} for r in rows],
                                 "auto_read": {"sheet": sheet, "view_title": main_view.get("title") or "", "signals": ["printed notes"],
                                               "single_source": True, "why": f"{len(rows)} views, each at its own printed scale"},
                                 "ts": main.datetime.now(main.timezone.utc).isoformat()}
        main._write_annotations(project_id, ann)
    listing = "; ".join(f"{r['title']} {r['label']}" for r in rows)
    return {"sheet_id": sid, "label": main_view["label"], "units_per_px": upp, "confirmed": True, "printed": True,
            "auto": True, "origin": ORIGIN_SAID, "views": [{k: r[k] for k in ("id", "label", "title", "bounds_norm")} for r in rows],
            "said": f"Scales read from {sheet}'s {len(rows)} view titles, each view at its own: {listing}", "source": VIA}


def survey(project_id: str, sheet_ids: list[str], *, apply: bool = True, person: bool = False) -> dict:
    """Every sheet of a set at once (the "Confirm all printed scales" action): {applied, kept, ask, summary}. ``ask``
    groups the sheets that need a person into one question with one-click choices per sheet."""
    import main
    import floor_auto
    applied, kept, ask = [], [], []
    for sid in sheet_ids:
        label = main._sheet_said_label(project_id, sid)
        try:
            missing = floor_auto.scale_missing(project_id, sid)
        except Exception:  # noqa: BLE001
            missing = True
        if not missing:
            kept.append({"sheet_id": sid, "sheet": label})
            continue
        got = ensure(project_id, sid, sheet_label=label) if apply else None
        if got:
            applied.append({**got, "sheet": label})
            continue
        d = decide(project_id, sid)
        if d.get("reason") == "views" and apply and person:
            got = apply_views(project_id, sid, d["views"], sheet_label=label)
            if got:
                applied.append({**got, "sheet": label})
                continue
        if d.get("decision") == "apply" and not apply:
            applied.append({"sheet_id": sid, "sheet": label, "label": d["label"], "would_apply": True,
                            "said": said(d["label"], label, d), "single_source": bool(d.get("single_source"))})
            continue
        ask.append({"sheet_id": sid, "sheet": label, "reason": d.get("reason"), "why": d.get("why") or "",
                    "choices": d.get("choices") or [], **({"views": d["views"]} if d.get("views") else {})})
    # the sheets a click settles first (views to pick from), then not to scale, then none printed
    order = {"views": 0, "conflict": 0, "several": 1, "unchecked": 2, "nts": 3, "none": 4}
    ask.sort(key=lambda a: order.get(a.get("reason") or "", 5))
    return {"applied": applied, "kept": kept, "ask": ask, "summary": ask_summary(ask)}


def ask_summary(ask: list[dict], shown: int = 8) -> str:
    """One question for the whole set: '3 sheets need a scale: A-501 (2 views), A-601 (not to scale), G-001 (no scale
    printed)'; past ``shown`` sheets, 'and N more'."""
    if not ask:
        return ""

    def why(a):
        n = len({c.get("label") for c in a.get("choices") or []})
        return {"views": f"{len(a.get('views') or [])} views boxed, each at its own scale", "several": f"{n} views", "conflict": "note and dimensions disagree", "nts": "not to scale",
                "none": "no scale printed",
                "unchecked": "not a plan view, unchecked" if n == 1 else f"{n} scales, unchecked"}.get(a.get("reason") or "", a.get("why") or "")
    head = f"{len(ask)} sheet{'s' if len(ask) != 1 else ''} need{'s' if len(ask) == 1 else ''} a scale: "
    more = f", and {len(ask) - shown} more" if len(ask) > shown else ""
    return head + ", ".join(f"{a['sheet']} ({why(a)})" for a in ask[:shown]) + more
