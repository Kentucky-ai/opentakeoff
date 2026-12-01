"""A sheet's viewport scales (calibration_regions) for the tools that analyse a whole sheet at the SHEET's scale.

A typical sheet is a main plan at the sheet scale plus one or two detail viewports at their own. A whole-sheet tool runs at
the sheet scale over what lies OUTSIDE every viewport and leaves what lies inside to be measured separately (it would be
wrong at the sheet's scale), and says so: "N viewport(s) measured separately". It never answers "no scale" just because a
sheet has viewports (Pass 2 siding coordinator rule).
"""
from __future__ import annotations


def boxes(sheet) -> list[list[float]]:
    """The viewports' page-fraction boxes [x0, y0, x1, y1] of a sheet row; [] when it has none or they are not supported."""
    from agent_runtime.calibration import context
    if not isinstance(sheet, dict):
        return []
    ctx = context(sheet)
    return [list(map(float, r["bounds_norm"])) for r in ctx.get("regions") or []] if ctx["support"] == "contained_regions" else []


def inside(bxs, x: float, y: float) -> bool:
    return any(b[0] <= x <= b[2] and b[1] <= y <= b[3] for b in bxs)


def line_inside(bxs, line_norm) -> bool:
    """A run (two page-fraction points) lies inside a viewport when its midpoint does."""
    (x0, y0), (x1, y1) = line_norm[0], line_norm[-1]
    return inside(bxs, (x0 + x1) / 2, (y0 + y1) / 2)


def ring_inside(bxs, verts_norm) -> bool:
    """An outline lies inside a viewport when its centroid (mean of its points) does."""
    pts = verts_norm or []
    return bool(pts) and inside(bxs, sum(p[0] for p in pts) / len(pts), sum(p[1] for p in pts) / len(pts))


def note(n: int) -> str:
    return f"{n} viewport{'' if n == 1 else 's'} measured separately"
