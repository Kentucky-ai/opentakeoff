"""Two safety checks ported from the open-source OpenTakeoff MCP server (mcp/src/scalewarn.ts, mcp/src/sweepGuard.ts),
pure and shared by every caller.

Mixed-scale honesty (OSS #153): an enlarged plan measured at the sheet scale is silently ~4x wrong on area. The
question here is ONE: does the measured region carry a scale note (the Plan Indexer's served scale notes, scale_warn.served_notes) that disagrees with the scale the quantities were figured at? Warn, never block: the region might
BE at the sheet scale with a detail's note merely nearby.

Seed too common (OSS #376): an 8 px seed (31 segments) committed 104 count markers — tree canopy, text and line ticks
— where the sheet had two of the symbol. A seed under SEED_SEGMENTS_FLOOR segments whose sweep clears more than
COMMON_MATCH_CEILING placements is refused unless the caller discriminates (variant_guard, exclude rects) or
seeds more of the symbol's own linework. The matches are still returned as found.
"""
from __future__ import annotations

import re

# notes sit BELOW their viewport ("1/2" = 1'-0"" under the blown-up toilet room): the reach goes further down than out
SCALE_NOTE_MARGIN_XY = 0.10
SCALE_NOTE_MARGIN_BELOW = 0.35
UPP_TOLERANCE = 0.05

SEED_SEGMENTS_FLOOR = 40
COMMON_MATCH_CEILING = 50


def expand_for_scale_notes(box: tuple[float, float, float, float]) -> tuple[float, float, float, float]:
    x0, y0, x1, y1 = box
    w, h = x1 - x0, y1 - y0
    return (x0 - w * SCALE_NOTE_MARGIN_XY, y0 - h * SCALE_NOTE_MARGIN_XY,
            x1 + w * SCALE_NOTE_MARGIN_XY, y1 + h * SCALE_NOTE_MARGIN_BELOW)


def mixed_scale_warning(notes: list[dict], box: tuple[float, float, float, float], adopted_upp: float | None,
                        adopted_label: str | None = None) -> str | None:
    """None = no disagreement (no note in reach, an agreeing note, or no adopted scale). ``notes`` are
    scale_labels.notes rows ({label, box}) and ``box`` the measured region, both in the same page frame."""
    import scale_labels
    if not adopted_upp or adopted_upp <= 0:
        return None
    rx0, ry0, rx1, ry1 = expand_for_scale_notes(box)
    for n in notes:
        b = n.get("box")
        if not b or len(b) != 4:
            continue
        cx, cy = (b[0] + b[2]) / 2, (b[1] + b[3]) / 2
        if not (rx0 <= cx <= rx1 and ry0 <= cy <= ry1):
            continue
        upp = scale_labels.label_upp(n["label"])
        if not upp or abs(upp - adopted_upp) / adopted_upp <= UPP_TOLERANCE:
            continue
        figured = f'"{adopted_label}"' if adopted_label else f"upp {adopted_upp:.6g}"
        return (f'Scale note "{n["label"]}" sits in or just below this region, but quantities were figured at {figured} '
                "— if this is an enlarged plan or detail viewport, these numbers are wrong. Look at the sheet image "
                "and set the right scale before trusting them.")
    return None


def sweep_commit_refusal(seed_segments: int | None, found: int, variant_guard: bool, negatives: int) -> str | None:
    """None = the commit proceeds; a string = refused, and why."""
    if variant_guard or negatives > 0 or seed_segments is None:
        return None
    if seed_segments >= SEED_SEGMENTS_FLOOR or found <= COMMON_MATCH_CEILING:
        return None
    return (f"commit refused: the seed is {seed_segments} segment(s) of linework and {found} placement(s) cleared the "
            "bar — geometry this small and this common on a sheet is tree canopy, text and line ticks as often as it "
            f"is the symbol. Nothing was proposed; the {found} placements are listed in the sheets' matches so you can "
            "look. To propose, say what you mean: variant_guard: true (the seed IS the whole symbol), exclude rects "
            f"around what you do NOT mean, or a seed rect that captures more of the symbol's own linework "
            f"({SEED_SEGMENTS_FLOOR}+ segments stands the guard down).")


def served_notes(project_id: str, sheet_id: str) -> tuple[list[dict], float, float] | None:
    """The sheet's scale notes ({label, box}, boxes in page points as shown) from the Plan Indexer's served text lines, and
    the shown page's (W, H); None when the Plan Indexer is not on for this account (nothing is read, nothing is said).
    A sheet that cannot be opened has no notes ([], 0, 0): no warning, not an error."""
    import os_reading
    if os_reading.use(project_id):
        return None      # no Plan Indexer, or one that has not read this set (refused, failed): nothing served to read
    from pathlib import Path

    import pdfdoc
    import scale_labels
    import served_reading
    import store
    from canvas_export import _parse_key
    fname, page_no = _parse_key(sheet_id)
    path = store.PROJECTS_DIR / project_id / "source" / Path(fname).name
    try:
        with pdfdoc.open_pdf(path) as doc:
            page = doc[page_no]
            m = page.rotation_matrix
            W, H = float(page.rect.width), float(page.rect.height)
        lines = served_reading.line_texts(path, page_no)
    except served_reading.NotIndexed:
        # a set the Plan Indexer has not read yet (or whose copy expired): nothing served to read, so no check. This runs
        # AFTER a proposal is written; raising here answered a saved proposal as a 503, and agents retried it into
        # duplicates (hand takeoff on an unindexed set, live 2026-12-03, main the same)
        return None
    except (FileNotFoundError, IndexError, ValueError, OSError):
        return [], 0.0, 0.0
    out = []
    for ln, text in lines:
        for label in scale_labels.scales_in(str(text)):
            r = pdfdoc.Rect(ln["bbox"]) * m
            r.normalize()
            out.append({"label": label, "box": (r.x0, r.y0, r.x1, r.y1)})
    return out, W, H


NOT_TO_SCALE = re.compile(r"\bNOT\s+TO\s+SCALE\b|\bN\.?T\.?S\.?(?![A-Za-z])", re.I)


def not_to_scale(project_id: str, sheet_id: str) -> bool:
    """True when the sheet's served text lines say NOT TO SCALE (NTS, N.T.S.), the Plan Indexer is on for this account and
    the sheet prints no scale of its own; setting a scale on it is then the person's guess, and the canvas says so. False
    with the Plan Indexer off, with a printed scale (a detail marked NTS is not the plan), or on a sheet that cannot be
    opened. The same served lines the mixed-scale warning reads: no new read."""
    import os_reading
    if os_reading.use(project_id):
        return False
    from pathlib import Path

    import scale_labels
    import served_reading
    import store
    from canvas_export import _parse_key
    fname, page_no = _parse_key(sheet_id)
    path = store.PROJECTS_DIR / project_id / "source" / Path(fname).name
    try:
        lines = served_reading.line_texts(path, page_no)
    except (FileNotFoundError, IndexError, ValueError, OSError):
        return False
    texts = [str(t) for _ln, t in lines]
    if any(scale_labels.scales_in(t) for t in texts):
        return False
    return any(NOT_TO_SCALE.search(t) for t in texts)


def printed_scales(project_id: str, sheet_id: str) -> list[str]:
    """The distinct scales the sheet prints, in reading order, when it prints MORE THAN ONE (a plan at 1/8" with a detail at
    3/16" and another at 1/4"); [] otherwise, and [] when the Plan Indexer is off (a printed-scale read is the Plan
    Indexer's: served_notes asks plan_reading, nothing is read and nothing is said)."""
    served = served_notes(project_id, sheet_id)
    if served is None:
        return []
    labels = list(dict.fromkeys(n["label"] for n in served[0]))
    return labels if len(labels) > 1 else []


def shapes_warnings(project_id: str, shapes: list[dict], sheets: list[dict]) -> list[dict]:
    """Mixed-scale warnings for proposed shapes ({sheet_id, verts_norm}); ``sheets`` are the annotations' sheet rows
    (units_per_px). The scale notes are the Plan Indexer's served reading (served_notes): with it off, no warning and no
    word. Nothing here is swallowed: a failure in this path raises, so a dead warning shows in the tests."""
    by_sheet: dict[str, list] = {}
    for s in shapes or []:
        verts = s.get("verts_norm") if isinstance(s, dict) else None
        if isinstance(verts, list) and len(verts) >= 2 and s.get("sheet_id"):
            by_sheet.setdefault(str(s["sheet_id"]), []).extend(v for v in verts if isinstance(v, (list, tuple)) and len(v) == 2)
    out = []
    upp_of = {str(s.get("sheet_id")): s.get("units_per_px") for s in sheets or [] if isinstance(s, dict)}
    for sheet_id, pts in by_sheet.items():
        upp = upp_of.get(sheet_id)
        if not pts or not isinstance(upp, (int, float)):
            continue
        served = served_notes(project_id, sheet_id)
        if served is None:
            return []          # the Plan Indexer is off: skip the whole check, say nothing
        notes, W, H = served
        if not notes:
            continue
        xs, ys = [p[0] * W for p in pts], [p[1] * H for p in pts]
        msg = mixed_scale_warning(notes, (min(xs), min(ys), max(xs), max(ys)), float(upp))
        if msg:
            out.append({"sheet_id": sheet_id, "warning": msg})
    return out
