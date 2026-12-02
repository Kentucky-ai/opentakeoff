"""Which model finds sit in a plan's existing / no-work area (live 2026-12-01, Baker County EOC A101).

A renovation plan draws the existing building beside the new work and names its spaces "(E) DISPATCH", "(E) OFFICE",
"EXISTING TRAINING". The plan models see walls, doors and windows there too, and booked them into the new work. A find
is taken as existing only when an existing-space label is clearly nearer to it than any new room (its room tag from the
Plan Indexer, or a room name printed on the sheet): ``RATIO`` keeps the walls and doors on the boundary between the two
(the new room's own door next to an existing room) in the new work. With no existing-space label on the sheet nothing
is moved, so a plan with no existing area is untouched.
"""
from __future__ import annotations

import math
import re
from pathlib import Path

RATIO = 0.6          # existing when the nearest existing label is closer than RATIO x the nearest new room
_EXISTING = re.compile(r"^\s*(\(E\)|\(EXIST(ING)?\)|EXISTING\b|EXIST\.)\s*\S", re.I)


def _labels(source: Path, page: int) -> tuple[list[tuple[float, float]], tuple[float, float]]:
    """(centres of existing-space labels in page points, page size)."""
    import pdfdoc
    out = []
    with pdfdoc.open_pdf(source) as doc:
        p = doc[page - 1]
        size = (p.rect.width, p.rect.height)
        for b in p.get_text("dict").get("blocks", []):
            for line in b.get("lines", []):
                text = "".join(s.get("text", "") for s in line.get("spans", []))
                if _EXISTING.match(text):
                    # the text's place is in the page's unrotated frame; the finds are on the page as drawn (/Rotate
                    # applied: Baker County EOC A100 is turned 90 degrees)
                    x0, y0, x1, y1 = line["bbox"]
                    q = pdfdoc.Point((x0 + x1) / 2, (y0 + y1) / 2) * p.rotation_matrix
                    out.append((q.x, q.y))
    return out, size


def _rooms(project_id: str, sheet_key: str, size) -> list[tuple[float, float]]:
    """Centres (page points) of the new rooms the Plan Indexer read on this sheet; [] without an index."""
    try:
        import project_record
        import store
        rec = project_record.load(store.PROJECTS_DIR / project_id)
    except Exception:  # noqa: BLE001 - no index: no rooms to compare with
        return []
    ents = (rec or {}).get("entities") or {}
    ents = ents.values() if isinstance(ents, dict) else ents
    out = []
    for e in ents:
        if not isinstance(e, dict) or e.get("kind") != "room":
            continue
        name = str((e.get("facts") or {}).get("name") or "").strip().upper()
        for s in e.get("sources") or []:
            b = s.get("bbox_norm") if isinstance(s, dict) else None
            # the room's name label only: a door tag carrying the room's number sits on the room's edge, not inside it
            if (s.get("sheet_id") == sheet_key and isinstance(b, (list, tuple)) and len(b) == 4 and name
                    and name in str(s.get("text") or "").upper()):
                out.append(((b[0] + b[2]) / 2 * size[0], (b[1] + b[3]) / 2 * size[1]))
    return out


def flags(project_id: str, sheet_key: str, points_norm: list[list[float]]) -> list[bool]:
    """For each find (its centre as a page fraction) whether it is in the sheet's existing area. All False when the
    sheet names no existing space or has no indexed rooms to compare with, or the sheet cannot be read."""
    if not points_norm:
        return []
    try:
        import page_tools
        import store
        file, page = page_tools.parse_key(sheet_key)
        existing, size = _labels(store.PROJECTS_DIR / project_id / "source" / Path(file).name, page)
    except Exception:  # noqa: BLE001 - an unreadable sheet moves nothing
        return [False] * len(points_norm)
    rooms = _rooms(project_id, sheet_key, size) if existing else []
    if not existing or not rooms:
        return [False] * len(points_norm)
    out = []
    for x, y in points_norm:
        at = (x * size[0], y * size[1])
        de = min(math.dist(at, q) for q in existing)
        dn = min(math.dist(at, q) for q in rooms)
        out.append(de < RATIO * dn)
    return out


def centre(verts) -> list[float]:
    xs, ys = [float(v[0]) for v in verts], [float(v[1]) for v in verts]
    return [sum(xs) / len(xs), sum(ys) / len(ys)]
