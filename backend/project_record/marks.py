"""Mark and item-word helpers the record readers share (answers.py, proposals.py).

The record itself is composed by the Plan Indexer (plan_indexer_client.py); these are the small, pure readers of a
stored record's printed marks and schedule rows.
"""
from __future__ import annotations

import re

from .schema import canonical, printed

_STOP = {"THE", "AND", "WITH", "FOR", "INC", "LLC", "CO", "CORP", "COMPANY", "OR", "EQUAL", "APPROVED", "BY", "TO",
         "OF", "SCHEDULE", "NONE", "TBD", "SEE", "SPEC", "SPECS"}


def _box_in(inner, outer, pad=0.004) -> bool:
    return bool(inner and outer) and inner[0] >= outer[0] - pad and inner[1] >= outer[1] - pad and \
        inner[2] <= outer[2] + pad and inner[3] <= outer[3] + pad


def product_item_type(holders, p) -> str:
    """The item type of a product the drawings print (resolve.item_type_of): its own words; else the title of the
    schedule whose region holds it, or the legend entry printed just above it in its column; the heading printed above
    it only last ("CABINETS" over a fire extinguisher cabinet's door product is no casework)."""
    from .resolve import item_type_of
    sheet, box = p.get("sheet") or "", p.get("bbox")
    sits_in = []
    for e in holders:
        if e["kind"] not in ("schedule", "legend") or not box or sheet not in (e.get("sheet_ids") or []):
            continue
        src = (e.get("sources") or [{}])[0]
        if e["kind"] == "schedule" and _box_in(box, src.get("bbox_norm")):
            sits_in.append(str(e["facts"].get("title") or ""))
        elif e["kind"] == "legend" and src.get("bbox_norm"):
            b = src["bbox_norm"]
            if 0 <= box[1] - b[3] <= 0.06 and min(box[2], b[2]) - max(box[0], b[0]) > -0.01:
                sits_in.append(f"{e['facts'].get('legend_title') or ''} {e['facts'].get('description') or ''}")
    return item_type_of(p.get("text") or "", " ".join(sits_in), p.get("heading") or "")


_REF_TOKEN = re.compile(r"(?<![A-Z0-9])([A-Z]{1,5})(\s?[-‐-―.]\s?|\s)?(\d{1,3}[A-Z]{0,2})"
                        r"((?:\s*[,&]\s*\d{1,3}[A-Z]?(?![A-Z0-9]))*)(?![A-Z0-9])")


_STATUS_SUFFIX = re.compile(r"\s*\((?:E|N|R|X|EX|EXIST\w*|NEW|RELOC\w*)\)\s*$", re.I)


def mark_core(text) -> str:
    """A printed mark's key without an existing / new status suffix: "EWH-1 (E)" → EWH1."""
    return canonical(_STATUS_SUFFIX.sub("", str(text or "")))


def mark_tokens(text) -> list[tuple[str, int]]:
    """(canonical mark, position) for every mark-shaped token of a cell, lists expanded ("HD-1,2" → HD1, HD2). A
    one-letter prefix counts only with a printed dash (L-1, never "A 2")."""
    out = []
    for m in _REF_TOKEN.finditer(printed(text)):
        pre, sep, num, more = m.group(1), m.group(2) or "", m.group(3), m.group(4) or ""
        if len(pre) == 1 and not sep.strip():
            continue
        out.append((pre + num, m.start()))
        for extra in re.findall(r"\d{1,3}[A-Z]?", more):
            out.append((pre + extra, m.start()))
    return out


_POINTER = re.compile(r"^\s*(?:SEE|REFER|REF\.?|PER|BY\s+(?:OWNER|OTHERS|GC|EC|MC|PC)|N/?A|TBD|VERIFY|MATCH|AS\s+SPEC|"
                      r"OWNER|OFOI|OFCI|CFCI|EXIST\w*)\b|^\s*[-‐-―]+\s*$", re.I)


_ITEM_COLS = re.compile(r"DESCRIPTION|\bTYPE\b|\bFIXTURE\b|\bITEM\b|\bNAME\b|\bEQUIPMENT\b|\bUNIT\b", re.I)


_NOT_ITEM_COLS = re.compile(r"MANUF|\bMFG|\bMFR|\bMODEL|\bCATALOG|\bTRIM\b|\bFLOW\b|\bMOUNTING HEIGHT|\bREMARK|\bNOTE|\bCOMMENT|"
                            r"\bCOLOR|\bFINISH\b|\bSIZE\b|\bVOLT|\bCONNECTION|\bWEIGHT", re.I)


_ITEM_STOP = _STOP | {"FIXTURE", "FIXTURES", "TYPICAL", "CONFIGURATIONS", "CONFIGURATION", "REFER", "DRAWINGS", "DRAWING",
                      "PLUMBING", "ARCHITECTURAL", "MECHANICAL", "ELECTRICAL", "PROVIDE", "NOTE", "NOTES", "TYPE", "TYP",
                      "UNIT", "UNITS", "ITEM", "DESCRIPTION", "MARK", "ALL", "FROM", "INTO", "SHALL", "EACH"}


_ITEM_SAME = {"HC": "ACCESSIBLE", "ADA": "ACCESSIBLE", "HANDICAP": "ACCESSIBLE", "HANDICAPPED": "ACCESSIBLE",
              "LAV": "LAVATORY", "LAVATORIES": "LAVATORY", "WC": "CLOSET", "CLOSETS": "CLOSET", "URINALS": "URINAL",
              "SINKS": "SINK", "UNDERMOUNT": "UNDERCOUNTER", "UNDERCOUNTER": "UNDERCOUNTER", "EWC": "COOLER",
              "COOLERS": "COOLER", "FOUNTAIN": "FOUNTAIN", "FOUNTAINS": "FOUNTAIN"}


def _item_words(row) -> set:
    """What a schedule row says the item is: its description / type / fixture columns (never its maker, model, size or
    remarks), first words of each, printed shorthands read alike (HC → ACCESSIBLE)."""
    out = set()
    for col, val in (row["facts"].get("cells") or {}).items():
        if not _ITEM_COLS.search(col) or _NOT_ITEM_COLS.search(col) or canonical(val) == canonical(col):
            continue
        if canonical(val) == canonical(row["facts"].get("key")):
            continue
        text = re.sub(r"\bUNDER[\s-]+(?:COUNTER|MOUNT(?:ED)?)\b", "UNDERCOUNTER", str(val or "").upper())
        words = re.findall(r"[A-Z][A-Z/]*", text)[:10]
        for w in words:
            w = _ITEM_SAME.get(w.replace("/", ""), w.replace("/", ""))
            if (len(w) >= 3 or w in ("HC",)) and w not in _ITEM_STOP:
                out.add(w)
    return out


RESOLVES = {
    "defined_by": ("code_without_row", "near_key", "legend_code_unmatched"),
    "near_key": ("near_key",), "use": ("row_without_use",), "finish": ("room_without_finish", "hatch_unresolved"),
    "hardware": ("opening_without_hardware_set",),
    "specified_in": ("hardware_set_without_spec", "spec_link_ambiguous", "spec_citation_unresolved"),
    "in_scope": ("spec_code_unused",), "same_as": ("mark_mismatch",),
    "references": ("callout_target_missing",), "code": ("legend_code_unmatched",), "scale": ("sheet_without_scale",),
    "condition": ("quantity_without_condition",), "quantity": ("condition_without_quantity",),
}
