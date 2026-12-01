"""Merge two extraction backends' raw fact dicts into one (the union config).

The finish-schedule eval proved Sonnet and Gemini fail on DIFFERENT documents and
the per-doc winner flips unpredictably (one model often returns nothing on a plan
set the other nails). Unioning their finish schedules lifts flooring-relevant recall
from ~57% single-model to ~96%. This module is the production copy of that merge —
kept out of ``evals/`` (test infra) so the pipeline doesn't import the harness.

``union_finish_schedule`` mirrors ``evals.router.union_by_tag`` exactly (primary
first, richest row wins ties) so production reproduces the scored baseline; a unit
test locks the two implementations together against the golden fixtures.
"""
from __future__ import annotations

import re
from typing import Any

# Scored fields, matching evals.scorers.FINISH_FIELDS: product+color are one identity.
_SCORED = ("manufacturer", "product_color", "size")


def norm_tag(s: Any) -> str:
    """Tag identity key — uppercase, drop separators so 'CPT-1' == 'CPT1' == 'CPT 1'.
    Identical to evals.scorers._norm_tag (the merge and the scorer must agree) and to
    the frontend's lib/tags.js normTag (the canvas and the commit must agree about
    what is a duplicate — see the module docstring in tags.js).

    An IDENTITY KEY, never a stored value: the tag the estimator typed is what gets
    persisted and shown. Compare with this; display the original."""
    return re.sub(r"[\s\-._]+", "", str(s or "").upper())


_norm_tag = norm_tag   # back-compat alias for this module's existing callers


# A trailing level suffix on a drawn condition — "LVP-02 — 2nd Floor", "CPT-1 - Level 3",
# "CT-02 – Ground". The separator is REQUIRED: a bare "LVT 2" or "CPT-2ND" is a tag, not
# a level, and guessing there would move real quantities onto the wrong line.
_LEVEL_SUFFIX = re.compile(
    r"\s+[—–-]\s*(?:"
    r"(?:\d{1,2}(?:st|nd|rd|th)|first|second|third|fourth|fifth|sixth|ground|upper|lower|basement|mezz(?:anine)?|roof)"
    r"(?:\s+(?:floor|flr|fl|level|lvl))?"
    r"|(?:floor|flr|level|lvl|l)\s*\d{1,2}"
    r")\.?\s*$",
    re.IGNORECASE,
)


def level_base_tag(s: Any) -> str:
    """The tag with a trailing level suffix removed, or "" when it carries none.

    Estimators split one scheduled finish by floor on the canvas ("LVP-02 — 2nd Floor")
    so the upper floors can carry their own build-up. The schedule still has ONE row
    for it, so the split conditions land on that row. Returns "" rather than the input
    when nothing was stripped, so callers can tell "no suffix" from "suffix removed"."""
    raw = str(s or "").strip()
    base = _LEVEL_SUFFIX.sub("", raw).strip()
    return base if base and base != raw else ""


def _field_value(row: dict, field: str) -> str:
    if field == "product_color":
        return " ".join(str(row.get(k) or "").strip() for k in ("product", "color")).strip()
    return str(row.get(field) or "").strip()


def _richness(row: dict) -> int:
    """How many scored fields this row fills — the tie-breaker when both models emit
    the same tag (keep the more complete extraction)."""
    return sum(1 for f in _SCORED if _field_value(row, f))


# Fields backfilled cell-by-cell on a tag collision (must match evals.router._MERGE_FIELDS).
_MERGE_FIELDS = ("manufacturer", "product", "color", "size", "description",
                 "location", "remarks", "source_sheet", "source_page")


def union_finish_schedule(primary: list[dict] | None, secondary: list[dict] | None) -> list[dict]:
    """Union rows by normalized tag; on a shared tag keep the richest row AND backfill its
    blank fields from the other row(s) — a cell-level merge, not whole-row-discard. Recall
    and precision are unchanged (same tags/rows); field accuracy rises (a size Sonnet had but
    Gemini didn't no longer lost). Primary iterated first wins the richness tie. Kept byte-for-
    byte identical to evals.router.union_by_tag (a test locks them together)."""
    best: dict[str, dict] = {}
    for rows in (primary, secondary):
        for r in rows or []:
            t = _norm_tag(r.get("tag"))
            if not t:
                continue
            cur = best.get(t)
            if cur is None:
                best[t] = dict(r)
                continue
            base = cur if _richness(cur) >= _richness(r) else dict(r)
            other = r if base is cur else cur
            for f in _MERGE_FIELDS:
                if _empty(base.get(f)) and not _empty(other.get(f)):
                    base[f] = other[f]
            best[t] = base
    return list(best.values())


def _empty(v: Any) -> bool:
    return v is None or v == "" or v == [] or v == {}


def _room_key(rm: dict) -> str:
    """Room identity for cross-leg union: building + room number/name, normalized (drop the
    word 'room', spaces, punctuation). Building-qualified so Room 101 in Building A and B stay
    DISTINCT (no multi-building undercount); '' when unkeyable."""
    b = str(rm.get("building_number") or "").strip().lower()
    n = re.sub(r"\broom\b|[\s\-._#]+", "", str(rm.get("number") or rm.get("name") or "").lower())
    return f"{b}|{n}" if n else ""


def _product_key(p: dict) -> str:
    t = _norm_tag(p.get("tag"))
    if t:
        return "t:" + t
    nm = re.sub(r"\s+", " ", str(p.get("name") or "").strip().lower())
    return "n:" + nm if nm else ""


def as_tag_list(v: Any) -> list[str]:
    """Coerce an extraction's tag field to a list of tags — the ONE place a bare
    string is allowed to become a list.

    An extraction backend routinely answers a `list[str]` field with a plain string
    (`"finish_wall": "WC-3"`), and every consumer here iterates the value. Iterating a
    string yields CHARACTERS, so `"WC-3"` became `["W", "C", "-", "3"]` — four
    phantom finish tags per room that then minted their own cross-reference rows.
    One real set carried nine of them (`S T - 1 R B W C 3`) and the Scope tab
    read as a wall of duplicates; the union merge did the same to `finish_floor`
    ("SPT-1" + ["SPT-1"] -> ["S","P","T","-","1","SPT-1"]), so it landed in raw.json
    too. Coerce at the boundary and the character class cannot form.

    Also drops blanks and de-dupes while preserving order.
    """
    if v is None:
        return []
    items = [v] if isinstance(v, str) else list(v) if isinstance(v, (list, tuple, set)) else [v]
    out: list[str] = []
    for x in items:
        t = str(x or "").strip()
        if t and t not in out:
            out.append(t)
    return out


# What a rejoined run has to look like to be trusted as one tag ("WC-3", "SPT-1")
# rather than several tags' wreckage run together ("ST-1RBWC3").
_TAG_SHAPE = re.compile(r"[A-Za-z]{1,5}-?\d{1,3}[A-Za-z]?")


def _is_subseq(needle: str, hay: str) -> bool:
    it = iter(hay)
    return all(c in it for c in needle)


def repair_tag_list(tags: Any) -> list[str]:
    """Undo an ALREADY character-exploded tag list (legacy models parsed before
    ``as_tag_list`` existed; raw.json keeps the shattered copy forever).

    A maximal RUN of single-character entries is the wreckage of one or more real
    tags — a lone tag never arrives shattered next to another lone tag. The run is
    consumed greedily against the multi-character tags standing beside it: the
    longest prefix that SPELLS one of them (as a subsequence) is that tag, already
    present, so the fragments go. Subsequence rather than equality because real
    rooms read ``["S","T","-","1","SPT-1"]`` — the "P" fragment had already been
    dropped by the paint-prefix rule before this saw the list.

    Whatever the whole tags cannot account for is dropped too: it is wreckage of a
    tag that can no longer be reconstructed, and the phantom rows it mints in the
    cross-reference are exactly the bug. The one exception is a list that is ONLY a
    run (``["W","C","-","3"]`` — a bare string iterated in full, nothing else in the
    field): there the run IS the tag, so it is rejoined when it reads like one.

    A legitimately single-character tag standing alone ("T" for transitions) is a
    run of one and always survives.
    """
    tags = as_tag_list(tags)
    whole = [t for t in tags if len(t) > 1]
    out, i = [], 0
    while i < len(tags):
        if len(tags[i]) != 1:
            out.append(tags[i])
            i += 1
            continue
        j = i
        while j < len(tags) and len(tags[j]) == 1:
            j += 1
        run = tags[i:j]
        i = j
        if len(run) < 2:
            out.extend(run)                     # a lone tag, not wreckage
            continue
        if not whole:
            spelled = "".join(run)
            out.append(spelled if _TAG_SHAPE.fullmatch(spelled) else "")
            continue
        k = 0
        while k < len(run):                     # consume the run tag by tag
            best = 0
            for w in whole:
                n = 1
                while k + n <= len(run) and _is_subseq("".join(run[k:k + n]), w):
                    best = max(best, n)
                    n += 1
            k += best or 1                      # unaccounted-for fragment: drop it
    return [t for t in out if t]


def _union_items(primary, secondary, key_fn, backfill, list_fields=()):
    """Union two item lists by key_fn, backfilling blanks and merging list fields. SAFE against
    double-count: every primary item is kept; a secondary item merges into its keyed twin (fills
    blanks, unions list fields — NEVER sums a quantity) or is appended if new; a secondary item
    that is UNKEYABLE is dropped (can't dedup it, so keeping it would risk inflating the takeoff)."""
    out, by_key = [], {}
    for it in primary or []:
        if not isinstance(it, dict):
            continue
        it = dict(it)
        out.append(it)
        k = key_fn(it)
        if k:
            by_key[k] = it
    for it in secondary or []:
        if not isinstance(it, dict):
            continue
        k = key_fn(it)
        if not k:
            continue                              # unkeyable secondary → skip (anti-double-count)
        host = by_key.get(k)
        if host is None:
            it = dict(it); out.append(it); by_key[k] = it
        else:
            for f in backfill:
                if _empty(host.get(f)) and not _empty(it.get(f)):
                    host[f] = it[f]
            for f in list_fields:
                if it.get(f):
                    # as_tag_list, not list(): a backend answering this field with a
                    # bare string would otherwise be iterated CHARACTER BY CHARACTER
                    # into the merged list. See as_tag_list's docstring.
                    cur = as_tag_list(host.get(f))
                    for x in as_tag_list(it[f]):
                        if x not in cur:
                            cur.append(x)
                    host[f] = cur
    return out


_ROOM_BACKFILL = ("area_sf", "perimeter_lf", "wall_sf", "substrate", "building_number", "name", "number")
_ROOM_LISTS = ("finish_tags", "finish_floor", "finish_base", "finish_wall")
_PRODUCT_BACKFILL = ("manufacturer", "product", "color", "size", "spec_section", "flooring_type",
                     "owner_furnished", "name", "tag")


def merge_extractions(primary: dict | None, secondary: dict | None) -> dict:
    """Merge two full raw extractions. finish_schedule, ROOMS, and PRODUCTS are now UNION'd
    across legs (was: primary-wholesale, discarding the secondary's rooms/products entirely
    when the primary was non-empty — the biggest silent merge loss). Rooms union safely by a
    building-qualified key (no double-count; areas backfilled, never summed). Everything else
    (scope_items/spec_lines/buildings/general/title_block) still prefers primary, secondary
    only when primary is empty."""
    primary = primary or {}
    if not isinstance(secondary, dict) or not secondary:
        return primary
    merged = dict(primary)
    merged["finish_schedule"] = union_finish_schedule(
        primary.get("finish_schedule") or [], secondary.get("finish_schedule") or [])
    merged["rooms"] = _union_items(
        primary.get("rooms") or [], secondary.get("rooms") or [],
        _room_key, _ROOM_BACKFILL, _ROOM_LISTS)
    merged["products"] = _union_items(
        primary.get("products") or [], secondary.get("products") or [],
        _product_key, _PRODUCT_BACKFILL)
    for k, v in secondary.items():
        if k in ("finish_schedule", "rooms", "products"):
            continue
        if _empty(merged.get(k)) and not _empty(v):
            merged[k] = v
    return merged
