"""Electrical branch wiring read as runs by circuit (owner 2026-12-04, an electrical plan).

A full electrical takeoff carries every device AND the branch circuit runs / home runs, each run named for the circuit
printed at its leader ("A-12", "B-27": panel letter, dash, circuit number) and booked under a wiring condition named for
the conductor / conduit callout the sheet prints ('2#12, 1#12G; 3/4"C'). Equipment-schedule tags beside a run ("C-951",
"U-904": three-digit, or a scheduled mark of the record) are never a circuit and never a system: the live run matched
100 wire runs (1,305 LF) to C-951 through the token "C" of a conduit callout, and asked 12 "which system?" questions.
"""
from __future__ import annotations

import math
import re
from collections import Counter

# panel (one or two letters, an optional digit: A, B, LP, H1) - circuit (1..2 digits), more circuits after commas
CIRCUIT = re.compile(r"^\s*([A-Z]{1,2}\d?)\s*-\s*(\d{1,2})((?:\s*[,/]\s*\d{1,2})*)\s*$")
# conductors + ground + conduit: '2#12, 1#12G; 3/4"C', "3#4, 1#10G IN 1-1/4\"C", '2#12,1#12G 3/4"C'
WIRING = re.compile(r"(\d+\s*#\s*\d{1,4}(?:\s*/\s*0)?(?:\s*,\s*\d+\s*#\s*\d{1,4}\s*G(?:ND)?)?)\s*[;,]?\s*(?:IN\s+)?"
                    r"((?:\d+\s*-\s*)?\d+(?:\s*/\s*\d+)?\s*\"?\s*C(?:OND(?:UIT)?)?)\b", re.I)
# a system hint the network reader took from a non-wiring source (air devices, ducts) is not a circuit run
NOT_WIRING_SOURCES = {"air device tags"}
DEFAULT_LABEL = "BRANCH WIRING"
MAX_RUN_FT = 100.0     # one network longer than this is background linework (walls), never one circuit's run


def circuit_of(tag: str, is_record_mark=None) -> str | None:
    """'A-12' -> 'A-12'; 'A-1,3,5' -> 'A-1,3,5'; an equipment tag ('C-951', 'EF-2' when scheduled) -> None."""
    m = CIRCUIT.match(str(tag or "").upper())
    if not m:
        return None
    if is_record_mark is not None and is_record_mark(tag):
        return None          # a scheduled mark (EF-2 exhaust fan, CE-1) is equipment, not a circuit
    rest = re.sub(r"\s+", "", m.group(3) or "")
    return f"{m.group(1)}-{int(m.group(2))}{rest}"


def circuits_near(net: dict, is_record_mark=None) -> list[str]:
    out = []
    for t in net.get("tags_near") or []:
        c = circuit_of(t, is_record_mark)
        if c and c not in out:
            out.append(c)
    return out


def norm_spec(text: str) -> str:
    m = WIRING.search(text or "")
    if not m:
        return ""
    cond = re.sub(r"\s+", "", m.group(1)).upper().replace(",", ", ")
    conduit = re.sub(r"\s+", "", m.group(2)).upper()
    conduit = re.sub(r"C(?:OND(?:UIT)?)?$", "C", conduit)
    if '"' not in conduit:
        conduit = conduit[:-1] + '"C'
    return f"{cond}; {conduit}"


def wiring_callouts(lines) -> list[dict]:
    """[(text, bbox_norm)] -> [{spec, at}] for every conductor / conduit callout printed on the sheet."""
    out = []
    for text, box in lines:
        spec = norm_spec(text)
        if spec:
            out.append({"spec": spec, "at": [(box[0] + box[2]) / 2, (box[1] + box[3]) / 2] if box else None})
    return out


def sheet_lines(project_id: str, sheet_id: str) -> list[tuple]:
    """Every text line of the sheet with its box in page fractions (visual frame). Never raises: [] on any failure."""
    try:
        import pdfdoc
        import systems_api
        path, page_no, _ = systems_api._source(project_id, sheet_id)
        doc = pdfdoc.open_pdf(str(path))
        try:
            pg = doc[page_no]
            m = pg.rotation_matrix
            r = pdfdoc.page_rect(pg)
            W, H = float(r.width), float(r.height)
            out = []
            for ln, t in pdfdoc.line_texts(pg):
                b = pdfdoc.Rect(ln["bbox"]) * m
                out.append((t, [min(b.x0, b.x1) / W, min(b.y0, b.y1) / H, max(b.x0, b.x1) / W, max(b.y0, b.y1) / H]))
            return out
        finally:
            try:
                doc.close()
            except Exception:   # noqa: BLE001
                pass
    except Exception:   # noqa: BLE001 - a sheet we cannot read keeps the generic wiring condition
        return []


def _in_column(c, callouts, tol=0.004) -> bool:
    """A callout one of three or more printed in one column is a schedule row's (an equipment connection schedule), not
    a run's: an electrical plan prints 3#12 / 2#12 / 3#4 rows at x 0.245, beside motor and fan tags."""
    if not c.get("at"):
        return True
    return sum(1 for o in callouts if o.get("at") and abs(o["at"][0] - c["at"][0]) <= tol) >= 3


def branch_default(callouts: list[dict]) -> str:
    """The sheet's branch-circuit callout: the commonest two-conductor one (a 120 V branch, '2#12, 1#12G; 3/4"C'),
    else the commonest of all, else ''."""
    two = Counter(c["spec"] for c in callouts if re.match(r"2#", c["spec"]))
    pick = two or Counter(c["spec"] for c in callouts)
    if not pick:
        return ""
    top = max(pick.values())
    return sorted(k for k, v in pick.items() if v == top)[0]


def spec_for(net: dict, callouts: list[dict], reach: float = 0.03) -> str:
    """The callout printed at the run (within `reach` of its box, page fractions, never a schedule column's), else the
    sheet's branch default, else ''."""
    box = net.get("bbox_norm")
    best, best_d = "", reach
    if box:
        for c in callouts:
            if _in_column(c, callouts):
                continue
            if not c.get("at"):
                continue
            x, y = c["at"]
            dx = max(box[0] - x, 0, x - box[2])
            dy = max(box[1] - y, 0, y - box[3])
            d = math.hypot(dx, dy)
            if d <= best_d:
                best, best_d = c["spec"], d
    return best or branch_default(callouts)


def condition_label(spec: str) -> str:
    return f"{DEFAULT_LABEL} {spec}"[:40] if spec else DEFAULT_LABEL


def wiring_networks(nets: list[dict], is_record_mark=None, min_ft: float = 3.0) -> tuple[list[dict], list[dict]]:
    """Split listed networks into (circuit runs, untagged runs in the circuit pens). A run is a circuit run when a circuit
    tag sits at it; an untagged run counts as branch wiring only when drawn in a pen the circuit runs use, and never
    one the network reader tied to air devices / ducts. Everything else (walls, equipment outlines) is left alone."""
    tagged, pens = [], Counter()
    for n in nets:
        if (n.get("system_source") or "") in NOT_WIRING_SOURCES:
            continue
        cs = circuits_near(n, is_record_mark)
        if cs and float(n.get("length_ft") or 0) <= MAX_RUN_FT and not n.get("double_line"):
            tagged.append({**n, "circuits": cs})
            pens[n.get("pen")] += 1
    if not tagged:
        return [], []
    # untagged runs are NOT taken: on an electrical plan the circuit pens also draw casework and walls (overlay check 2026-12-04),
    # so a run with no circuit tag at it is never booked as wiring
    untagged: list = []
    return tagged, untagged


def homeruns(lines, is_record_mark=None, callouts=None) -> list[dict]:
    """One home run per circuit printed on the plan: [{circuit, at, spec}]. Many power plans draw no branch runs at all,
    only the curved home-run arrow with its circuit tag (an electrical plan: every drawn network a circuit tag sat beside was
    casework or a wall, overlay 2026-12-04), so the circuit tags ARE the wiring takeoff: one home run each, located at
    its tag. A tag repeated with "(TIE)" is tied into that circuit, not another home run. Schedule columns are skipped."""
    callouts = callouts or []
    seen, out = set(), []
    for text, box in lines:
        c = circuit_of(text, is_record_mark)
        if not c or c in seen or not box:
            continue
        cy = (box[1] + box[3]) / 2
        if any(o.get("at") and abs(o["at"][1] - cy) < 0.006 and _in_column(o, callouts) for o in callouts):
            continue         # a schedule row's circuit column (B-8 beside '2#12, 1#12G; 3/4"C'), not a home run
        seen.add(c)
        at = [(box[0] + box[2]) / 2, (box[1] + box[3]) / 2]
        out.append({"circuit": c, "at": at, "spec": spec_for({"bbox_norm": box}, callouts)})
    return out
