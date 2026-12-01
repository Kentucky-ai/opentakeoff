"""Door-type source regions from cached index text, never a PDF read in the viewer.

Only exact scheduled type labels outside tables qualify. A printed DOOR TYPES /
DOOR ELEVATIONS heading must introduce the group. Multiple candidates are retained
for review; no candidate is an invented elevation or a room/door-number match.
"""
from __future__ import annotations
import re


def key(value):
    return re.sub(r"[^A-Z0-9]", "", str(value or "").upper())


def type_keys(value):
    return {key(v) for v in re.split(r"[,;/]", str(value or "")) if key(v)}


def build(entities, pages):
    known = set()
    excluded = {}
    for e in entities.values():
        f = e.get("facts") or {}
        if e.get("kind") == "opening" and f.get("type") == "door":
            known |= type_keys(f.get("door_type"))
        is_table = e.get("kind") in {"schedule", "row"} and (f.get("kind") in {"door", "window", "hardware"}
                   or re.search(r"\bSCHEDULE\b|\bHARDWARE\b", str(f.get("table_title") or f.get("title") or ""), re.I))
        if is_table or e.get("kind") in {"note", "legend"}:
            for s in e.get("sources") or []:
                if s.get("sheet_id") and s.get("bbox_norm"):
                    excluded.setdefault(s["sheet_id"], []).append(s["bbox_norm"])
    result = {}
    for sheet, page in pages.items():
        items = [r for r in page.get("items", []) if len(r) >= 5 and all(isinstance(v, (int, float)) for v in r[1:5])]
        headings = [r for r in items if re.fullmatch(r"DOOR\s+(?:TYPES?|ELEVATIONS?)", str(r[0]).strip(), re.I)]
        for heading in headings:
            labels = []
            for r in items:
                text, x0, y0, x1, y1 = r[:5]
                code = key(text)
                if code not in known or not (heading[4] < y0 < .97 and max(0, heading[1] - .06) <= x0 < .90):
                    continue
                if any(b[0] <= (x0+x1)/2 <= b[2] and b[1] <= (y0+y1)/2 <= b[3] for b in excluded.get(sheet, [])):
                    continue
                labels.append((code, r))
            # One isolated letter is not enough evidence to define a type group.
            if len(labels) < 2:
                continue
            # Include sibling labels of the same type prefix so an unscheduled type
            # still bounds the crop of its scheduled neighbour.
            prefixes = {re.match(r"[A-Z]+", c).group() for c, _ in labels if re.match(r"[A-Z]+", c)}
            bounds = [r for r in items if re.fullmatch(r"[A-Z]{1,3}\s*\d{0,2}", str(r[0]).strip())
                      and re.sub(r"[\d\s]", "", str(r[0]).strip()) in prefixes
                      and heading[4] < r[2] < .97 and max(0, heading[1] - .06) <= r[1] < .90
                      and not any(b[0] <= (r[1]+r[3])/2 <= b[2] and b[1] <= (r[2]+r[4])/2 <= b[3] for b in excluded.get(sheet, []))]
            for code, r in labels:
                cx = (r[1]+r[3])/2
                same_row = [(b[1]+b[3])/2 for b in bounds if abs(b[2]-r[2]) < .025]
                left = max([max(0, heading[1]-.02)] + [(x+cx)/2 for x in same_row if x < cx-.01])
                right = min([.90] + [(x+cx)/2 for x in same_row if x > cx+.01])
                above = [b[4] for b in bounds if b[4] < r[2]-.03 and left <= (b[1]+b[3])/2 <= right]
                above += [b[4] for b in items if str(b[0]).strip().upper() == "FRAME" and heading[4] < b[4] < r[2] and left <= (b[1]+b[3])/2 <= right]
                top = max([heading[4]+.008, r[2]-.30] + [y+.012 for y in above])
                box = [round(left,6), round(top,6), round(right,6), round(min(.98,r[4]+.012),6)]
                if box[2]-box[0] < .025 or box[3]-box[1] < .04:
                    continue
                candidate = {"sheet": sheet, "box": box, "type": str(r[0]).strip(), "label_box": list(r[1:5]),
                             "basis": "scheduled type label under the printed door-type heading"}
                if candidate not in result.setdefault(code, []):
                    result[code].append(candidate)
    return result
