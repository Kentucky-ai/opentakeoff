"""Flooring page suggestions; the person decides which pages to read."""
import os
import re

# Division 9 page triage keywords — moved verbatim from pipeline.py so the
# child owns the whole curate decision. pipeline re-exports for its callers.
_FLOOR_KW = (
    "finish schedule", "finish plan", "floor finish", "floor pattern", "flooring", "finish legend",
    "finish key", "room finish", "material legend", "floor transition", "transition detail",
    "wall base", "rubber base", "resilient", "carpet", "luxury vinyl", " lvt ", " vct ", "terrazzo",
    "quarry tile", "ceramic tile", "porcelain tile", "polished concrete", "epoxy floor", "sealed concrete",
    "thinset", "underlayment", "moisture vapor", "division 09", "division 9", "section 09", " 09 6", "0965", "0968",
)
_EXCL_KW = (
    "structural", "mechanical", "electrical", "plumbing", "geotechnical", "hvac", "fire protection",
    "fire alarm", "low voltage", "telecom", "reflected ceiling", "ceiling plan", " rcp ", "door schedule",
    "window schedule", "roof plan", "framing plan", "foundation plan", "power plan", "lighting plan",
    "panel schedule", "piping", "grading plan", "drainage", "utility plan", "landscape", "fixture schedule",
)


# A finish-schedule / material-legend page lists many material tag codes (CPT-1, LVT2,
# RB1, SPVCT1, …). Such a page carries real flooring content even when it has no keyword
# header — that's the recall gap the page-selection eval caught (a hotel set's p2:
# 6 flooring tags, no keyword, dropped). Prefix >=2 letters excludes sheet numbers (A101)
# and single-letter callout noise; >= _TAG_DENSE_MIN distinct codes marks a schedule/legend.
_TAG_RE = re.compile(r"\b[A-Z]{2,6}[- ]?\d{1,3}[A-Z]?\b")
# HOTELS write finish schedules as a NUMERIC INDEX — bare codes 1xx floor / 2xx base /
# 3xx wall / 4xx ceiling / 5xx elevator (e.g. 100, 210, 320, 336A) with NO letter prefix,
# so _TAG_RE scores them 0 and the index's continuation pages get DROPPED (a hotel set: the
# 300-series wall-tile pages 22-27 dropped → 7 flooring tags lost). Hotel sets are
# common, so this is the case that matters. Count these toward density too — but
# ONLY as a legend when MANY DISTINCT codes appear (a floor plan's room numbers or a stray
# dimension won't clear _TAG_DENSE_MIN); a 4-digit year like 2020 can't match (\b + 3 digits).
_NUM_TAG_RE = re.compile(r"\b[1-5]\d{2}[A-Z]?\b")
_TAG_DENSE_MIN = 5



def _tag_density(text: str) -> int:
    """Distinct LETTERED tag codes (CPT-1, LVT2) — a strong finish-legend signal on their own."""
    return len({re.sub(r"[- ]", "", m.group(0)).upper() for m in _TAG_RE.finditer(text or "")})


def _numeric_index_density(text: str) -> int:
    """Distinct bare numeric finish-index codes (100-599). NOISY on its own — a floor PLAN
    is full of room numbers (101, 102, 210…) that clear any count — so the keep-rule requires
    these to CO-OCCUR with a legend/finish hint (see _page_is_flooring), which a finish-index
    continuation page has and a plain room plan does not."""
    return len({m.group(0).upper() for m in _NUM_TAG_RE.finditer(text or "")})


# Soft finish/legend hints — enough context that a page of bare numeric codes is a finish
# INDEX (which lists these words) rather than a floor plan (whose numerics are room numbers).
_LEGEND_HINT = (
    "finish", "material", "flooring", "carpet", "tile", "resilient", "vinyl", " lvt ", " vct ",
    "base", "transition", "grout", "schedule", "legend", "index", "manufacturer", "color", "spec",
)


def _page_is_flooring(text: str) -> bool:
    t = " " + re.sub(r"\s+", " ", (text or "").lower()) + " "
    if any(k in t for k in _FLOOR_KW):
        return True
    if any(k in t for k in _EXCL_KW):
        return False   # non-flooring schedules (door/window/MEP) drop BEFORE tag-density
    # Tag-dense finish schedule/legend page with no keyword header → keep (recall-biased).
    if _tag_density(text) >= _TAG_DENSE_MIN:
        return True
    # Numeric finish-INDEX continuation page (hotels): many bare codes AND a legend/finish
    # hint. The hint co-occurrence is what keeps a finish-index page (a 300-series
    # wall-tile page) while dropping a floor PLAN whose only numerics are room numbers — the fix
    # for the SPLINE_NUMERIC_INDEX_TRIAGE over-keep (a hotel set's sheets 191/193). Kill-switch honored.
    if (os.getenv("SPLINE_NUMERIC_INDEX_TRIAGE", "1") == "1"
            and _numeric_index_density(text) >= _TAG_DENSE_MIN
            and any(k in t for k in _LEGEND_HINT)):
        return True
    # an architectural plan/elevation/detail/schedule page — keep for room + finish context
    arch = re.search(r"\ba[\- ]?\d{2,3}[a-z]?\b", t) is not None
    return arch and any(k in t for k in (
        " floor plan", " enlarged plan", " interior elevation", " interior detail", " details ",
        " cover ", " general notes", " abbreviation", " schedule",
    ))



def suggests_page(text: str) -> bool:
    return _page_is_flooring(text)
