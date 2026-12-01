"""Per schedule row: the drawn tags the plan index observed on the drawings that resolve to it.

Built only from the existing source-links index (tag_definition links over the shared tag census). These are
observations, not counted quantities: tag recall is not certified, so a row with no observation is "not seen", never
"absent", and nothing here becomes a takeoff count without a person accepting it. Tags seen on the plans whose key
looks like a row of a table (same letter prefix and digit form) but resolve to no row are listed per table, as
candidates to check."""
from __future__ import annotations

import re
from collections import defaultdict

from reading.source_links import VERSION, _query_lookup, canonical

MAX_BOXES = 40
MAX_UNSCHEDULED = 60


def _shape(row_key: str) -> str | None:
    """The form of a row key: letter prefix + digit count ("D101" -> "D#3"); None for a key with no digits."""
    m = re.fullmatch(r"([A-Z]*)[-. ]?(\d{1,5})([A-Z]?)", canonical(row_key))
    return f"{m.group(1)}#{len(m.group(2))}" if m else None


def _others(nodes: dict, row_ids) -> list[dict]:
    """The other schedule rows a drawn tag could belong to, as the person reads them: row key, schedule title, sheet."""
    out = []
    for rid in sorted(row_ids):
        row = nodes.get(rid) or {}
        table = nodes.get(row.get("table_id")) or {}
        out.append({"row": str(row.get("row_key") or ""), "table": table.get("text") or row.get("table_title") or "",
                    "sheet": table.get("sheet") or row.get("sheet") or ""})
    return out[:6]


def summarize(index) -> dict:
    if not index or index.get("version") != VERSION:
        return {"tables": [], "available": False,
                "note": "The source-links index is not built for the current drawings; rebuild the plan index."}
    nodes, _ = _query_lookup(index)
    seen = defaultdict(list)          # row id -> resolved plan observations
    ambiguous = defaultdict(int)      # row id -> plan tags that could be this row or another
    ambiguous_with = defaultdict(set)   # row id -> the other rows those tags could be (named for the person, UX #10)
    ambiguous_boxes = defaultdict(list)   # row id -> where those tags are drawn
    unresolved = []                   # plan tags resolving to no row
    for link in index.get("links") or []:
        if link.get("kind") != "tag_definition":
            continue
        tag = nodes.get(link.get("source"))
        if not tag or tag.get("location") != "plan":
            continue
        targets = [t for t in link.get("targets") or [] if t in nodes]
        if link.get("status") == "resolved" and targets:
            seen[targets[0]].append(tag)
        elif targets:
            for t in targets:
                ambiguous[t] += 1
                ambiguous_with[t].update(o for o in targets if o != t)
                if tag.get("bbox") and len(ambiguous_boxes[t]) < MAX_BOXES:
                    ambiguous_boxes[t].append([tag["sheet"], tag["bbox"]])
        else:
            unresolved.append(tag)
    tables = {}
    for n in nodes.values():
        if n.get("kind") != "row" or not n.get("table_id"):
            continue
        table = nodes.get(n["table_id"]) or {}
        entry = tables.setdefault(n["table_id"], {"sheet": table.get("sheet") or n["sheet"], "title": table.get("text") or n.get("table_title") or "",
                                                  "rows": {}, "shapes": defaultdict(int)})
        obs = seen.get(n["id"], [])
        by_sheet = defaultdict(int)
        for tag in obs:
            by_sheet[tag["sheet"]] += int(tag.get("multiplier") or 1)
        row_key = str(n.get("row_key") or "")
        prior = entry["rows"].get(row_key)
        row = {"plan": sum(by_sheet.values()), "by_sheet": dict(by_sheet), "ambiguous": ambiguous.get(n["id"], 0),
               **({"ambiguous_with": _others(nodes, ambiguous_with[n["id"]]), "ambiguous_boxes": ambiguous_boxes[n["id"]]}
                  if ambiguous.get(n["id"]) else {}),
               "boxes": [[t["sheet"], t["bbox"]] for t in obs if t.get("bbox")][:MAX_BOXES],
               "recognition": sorted({str(t.get("recognition") or "") for t in obs} - {""})}
        if prior:   # a continued schedule or a repeated printed row: one row key, observations once, duplicates noted
            row = {**prior, "duplicate": prior.get("duplicate", 1) + 1}
        entry["rows"][row_key] = row
        if (shape := _shape(row_key)):
            entry["shapes"][shape] += 1
    out = []
    for entry in tables.values():
        shapes = {s for s, count in entry.pop("shapes").items() if count >= 2}
        known = {canonical(k) for k in entry["rows"]}
        extra = defaultdict(lambda: {"plan": 0, "by_sheet": defaultdict(int), "boxes": []})
        for tag in unresolved:
            k = canonical(tag.get("text"))
            if k in known or _shape(k) not in shapes:
                continue
            e = extra[k]
            e["plan"] += int(tag.get("multiplier") or 1)
            e["by_sheet"][tag["sheet"]] += int(tag.get("multiplier") or 1)
            if tag.get("bbox") and len(e["boxes"]) < MAX_BOXES:
                e["boxes"].append([tag["sheet"], tag["bbox"]])
        entry["unscheduled"] = [{"tag": k, "plan": e["plan"], "by_sheet": dict(e["by_sheet"]), "boxes": e["boxes"]}
                                for k, e in sorted(extra.items())][:MAX_UNSCHEDULED]
        out.append(entry)
    return {"tables": out, "available": True,
            "note": "Drawn-tag observations, not counted quantities; tag recall is not certified, so 'not seen' is not 'absent'."}
