"""Plain-dict shapes of the project record (docs/plans/2026-10-27-project-record.md, "Contract: backend/project_record/").

Entity   {id, kind, key, label, sheet_ids[], facts{}, sources[{sheet_id, bbox_norm, text, via}], links[link_id], status}
Link     {id, from, to, rel, method, confidence, source{sheet_id, bbox_norm, text}, revision}
Conflict {id, about, field, values[{value, source, method}], status, resolution?}
Unresolved {id, kind, entity_id, why, candidates[], suggested_action}

No dataclasses: the record is stored as JSON and read by the API, the agent and the UI as it is.
"""
from __future__ import annotations

import hashlib
import json
import re

KINDS = ("sheet", "room", "opening", "code", "schedule", "row", "legend", "note", "spec", "condition", "quantity", "abbreviation",
         "hardware_set", "scope_key", "detail", "assembly", "wall_type", "door_placed", "window_placed", "wall_run")
RELS = ("defined_by", "located_in", "shown_on", "specified_in", "keyed_to", "references", "hardware", "measured_as",
        "for_code", "supersedes", "excludes", "abbreviation", "served_by")
METHODS = ("exact_key", "normalized_key", "near_key", "same_sheet_position", "printed_reference", "legend_match",
           "room_region", "leader", "aligned_position",
           "family_match", "product_match",
           "person", "takeoff")
STATUSES = ("ok", "conflict", "unresolved")
UNRESOLVED_KINDS = ("code_without_row", "row_without_use", "room_without_finish", "opening_without_hardware_set",
                    "hardware_set_without_spec", "callout_target_missing", "near_key", "legend_code_unmatched",
                    "sheet_without_scale", "quantity_without_condition", "condition_without_quantity",
                    "stack_unplaced", "spec_code_unused", "spec_link_ambiguous", "spec_citation_unresolved",
                    "hatch_unresolved", "index_sheet_missing", "mark_mismatch")
# A conflict's field names what disagrees; these are the computed families (contract "Conflict" examples).
CONFLICT_FIELDS = ("description", "product", "area", "revision", "floor", "base", "ceiling")

MAX_SOURCES = 25          # per entity; the total is kept in facts.occurrences_total
MAX_TEXT = 600


def canonical(text) -> str:
    """The normalized key: case and punctuation removed (CPT-1, CPT1, cpt 1 → CPT1)."""
    return re.sub(r"[^A-Z0-9]", "", str(text or "").upper())


def printed(text) -> str:
    return " ".join(str(text or "").split()).upper()


def digest(value, n: int = 16) -> str:
    return hashlib.sha256(json.dumps(value, sort_keys=True, ensure_ascii=False, separators=(",", ":"),
                                     default=str).encode()).hexdigest()[:n]


def entity_id(kind: str, key: str) -> str:
    return f"{kind}:{key}"


def norm_entity_id(value: str) -> str:
    """A caller's id in the record's form: `code:CPT-2` → `code:CPT2`, `room:a-110` → `room:A110`."""
    value = str(value or "").strip()
    kind, sep, rest = value.partition(":")
    if not sep:
        return value
    if kind == "hardware_set":
        from .plans import hw_key
        return f"hardware_set:{hw_key(rest)}"
    if kind in ("code", "room", "opening"):
        family = ""
        if "@" in rest:
            rest, _, family = rest.partition("@")
        return f"{kind}:{canonical(rest)}" + (f"@{family.lower()}" if family else "")
    if kind == "spec":
        from reading.source_links import spec_number
        return f"spec:{spec_number(rest) or rest.strip()}"
    return value


def source(sheet_id: str = "", bbox=None, text: str = "", via: str = "") -> dict:
    out = {"sheet_id": sheet_id or "", "bbox_norm": list(bbox) if _box(bbox) else None,
           "text": str(text or "")[:MAX_TEXT], "via": via}
    return out


def link_source(sheet_id: str = "", bbox=None, text: str = "") -> dict:
    return {"sheet_id": sheet_id or "", "bbox_norm": list(bbox) if _box(bbox) else None, "text": str(text or "")[:MAX_TEXT]}


def new_entity(kind: str, key: str, label: str = "", *, sheet_ids=(), facts=None, sources=()) -> dict:
    return {"id": entity_id(kind, key), "kind": kind, "key": key, "label": label or key,
            "sheet_ids": list(dict.fromkeys(s for s in sheet_ids if s)), "facts": dict(facts or {}),
            "sources": list(sources)[:MAX_SOURCES], "links": [], "status": "ok"}


def new_link(frm: str, to: str, rel: str, method: str, confidence: float, src: dict | None = None,
             revision: str | None = None) -> dict:
    assert rel in RELS, rel
    assert method in METHODS, method
    lid = "lnk_" + digest([frm, to, rel, method])
    return {"id": lid, "from": frm, "to": to, "rel": rel, "method": method,
            "confidence": round(max(0.0, min(1.0, float(confidence))), 3),
            "source": src or link_source(), "revision": revision}


def new_conflict(about: str, field: str, values: list[dict]) -> dict:
    return {"id": "cfl_" + digest([about, field, [v.get("value") for v in values]]), "about": about, "field": field,
            "values": values, "status": "open"}


def new_unresolved(kind: str, entity: str, why: str, candidates=(), suggested_action: str = "", discriminator: str = "") -> dict:
    """Ids are stable across rebuilds (kind + entity, plus a discriminator where one entity has several), so a
    person's correction finds its item again."""
    assert kind in UNRESOLVED_KINDS, kind
    return {"id": "unr_" + digest([kind, entity, discriminator] if discriminator else [kind, entity]), "kind": kind, "entity_id": entity, "why": why,
            "candidates": list(candidates), "suggested_action": suggested_action}


def add_source(entity: dict, src: dict) -> None:
    facts = entity["facts"]
    facts["occurrences_total"] = int(facts.get("occurrences_total") or len(entity["sources"])) + 1
    if src.get("via") == "drawn_tag":     # tags drawn on plans only: a schedule row or legend naming the mark is no placement
        facts["drawn_tags_total"] = int(facts.get("drawn_tags_total") or 0) + 1
    if len(entity["sources"]) < MAX_SOURCES and src not in entity["sources"]:
        entity["sources"].append(src)
    if src.get("sheet_id") and src["sheet_id"] not in entity["sheet_ids"]:
        entity["sheet_ids"].append(src["sheet_id"])


def _box(value) -> bool:
    return (isinstance(value, (list, tuple)) and len(value) == 4
            and all(isinstance(v, (int, float)) for v in value) and value[0] <= value[2] and value[1] <= value[3])


def osa_distance(a: str, b: str) -> int:
    """Optimal string alignment distance: a transposition (PFT ↔ PTF) is one edit."""
    la, lb = len(a), len(b)
    d = [[0] * (lb + 1) for _ in range(la + 1)]
    for i in range(la + 1):
        d[i][0] = i
    for j in range(lb + 1):
        d[0][j] = j
    for i in range(1, la + 1):
        for j in range(1, lb + 1):
            cost = 0 if a[i - 1] == b[j - 1] else 1
            d[i][j] = min(d[i - 1][j] + 1, d[i][j - 1] + 1, d[i - 1][j - 1] + cost)
            if i > 1 and j > 1 and a[i - 1] == b[j - 2] and a[i - 2] == b[j - 1]:
                d[i][j] = min(d[i][j], d[i - 2][j - 2] + 1)
    return d[la][lb]


_SPLIT = re.compile(r"^([A-Z]+)(\d+)([A-Z]?)$")


def near_keys(key: str, defined: set[str]) -> list[str]:
    """Defined keys one edit from `key` in the LETTER part with the same number (PFT2 → PTF2, PT1 → PTL1). A number
    difference (CPT3 vs CPT2) is a different code, never a near key."""
    m = _SPLIT.match(key)
    if not m or len(key) < 2:
        return []
    out = []
    for other in defined:
        if other == key:
            continue
        n = _SPLIT.match(other)
        if not n or n.group(2) != m.group(2) or n.group(3) != m.group(3):
            continue
        if osa_distance(m.group(1), n.group(1)) == 1:
            out.append(other)
    return sorted(out)
