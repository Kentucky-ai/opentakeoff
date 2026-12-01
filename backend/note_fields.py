# SPDX-License-Identifier: AGPL-3.0-only
# Copyright 2026 Kentucky AI and the OpenTakeoff contributors. Ported from Kentucky-ai/opentakeoff (7e3986b);
# see THIRD-PARTY-NOTICES.md.
"""Live {{qty}} in a note's text, for the marked set (the canvas twin is frontend/src/lib/noteFields.js, ported from the
open-source app 2026-11-20).

The STORED text keeps the template; a field resolves at display time against the note's LINKED condition
(markup.condition_id), never by name. The quantity is the MEASURED one, multiplier applied and no waste: the same number
the canvas's live counter shows (lib/totals.js conditionTotals), every nonzero unit listed SF, LF, EA. A field that can't
resolve stays literal (never blank, never 0) so a broken note is obvious on the printed set.
"""
from __future__ import annotations

import re

FIELD = re.compile(r"\{\{\s*([^{}]*?)\s*\}\}")
_M2_PER_SF = 0.09290304
_M_PER_FT = 0.3048


def _fmt(n: float) -> str:
    """lib/liveCounter.js fmtQty: thousands separators, up to 2 decimals, trailing zeros trimmed."""
    import math
    r = math.floor(n * 100 + 0.5) / 100
    return f"{r:,.2f}".rstrip("0").rstrip(".")


def qty_labels(conditions: list[dict], shapes: list[dict], units: str = "imperial") -> dict[str, str]:
    out = {}
    for c in conditions or []:
        mine = [s for s in shapes or [] if s.get("condition_id") == c.get("id")]
        if not mine:
            continue
        mult = c.get("multiplier") or 1
        floor = wall = border = lf = ea = 0.0
        for s in mine:
            cp = s.get("computed") or {}
            role = s.get("measure_role")
            if role == "floor_area":
                floor += float(cp.get("area_sf") or 0)
            elif role == "deduct":
                floor -= 0 if s.get("cuts_shape_id") else float(cp.get("area_sf") or 0)
            elif role == "surface_area":
                wall += float(cp.get("area_sf") or 0)
            elif role == "linear":
                lf += float(cp.get("perimeter_lf") or 0)
                border += float(cp.get("area_sf") or 0)
            elif role == "count":
                ea += float(cp.get("count") or 1)
        total, lf, ea = (floor + wall + border) * mult, lf * mult, ea * mult
        parts = []
        if round(total, 2):
            parts.append(f"{_fmt(total * _M2_PER_SF)} m²" if units == "metric" else f"{_fmt(total)} SF")
        if round(lf, 2):
            parts.append(f"{_fmt(lf * _M_PER_FT)} m" if units == "metric" else f"{_fmt(lf)} LF")
        if ea:
            parts.append(f"{_fmt(ea)} EA")
        if parts:
            out[c["id"]] = " · ".join(parts)
    return out


def resolve_note(text, condition_id, labels: dict[str, str]) -> tuple[str, list[str]]:
    s = text if isinstance(text, str) else ""
    if "{{" not in s:
        return s, []
    unresolved = []
    label = labels.get(condition_id) if isinstance(condition_id, str) and condition_id else None

    def sub(m):
        if m.group(1).lower() == "qty" and label:
            return label
        unresolved.append(m.group(0))
        return m.group(0)
    return FIELD.sub(sub, s), unresolved


def resolve_markup(m: dict, labels: dict[str, str]) -> dict:
    """The markup with its text resolved: the same dict back when it carries no field."""
    if not isinstance(m, dict) or "{{" not in str(m.get("text") or ""):
        return m
    text, unresolved = resolve_note(m.get("text"), m.get("condition_id"), labels)
    return {**m, "text": text, **({"field_warn": True} if unresolved else {})}
