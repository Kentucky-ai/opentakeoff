"""Room numbers a schedule writes against the floor plans' own (held-out sets 22-24, County: M6.01 and P6.01 put
JANITOR at 103 and 107, the IDF at 114 and the 911 call center at 109, where the architectural plans number them 102, 109
and 111; the chat repeated the schedule's numbers as the rooms'). The floor plans' room tags in the plan index decide."""
import collections
import re
from pathlib import Path

_CELL = re.compile(r"\b([A-Z][A-Z/&' -]{1,40}?)\s+(\d{3})\b")
_CACHE: dict = {}


def plan_rooms(project_dir: Path) -> tuple[dict, dict]:
    """({name: number}, {number: name}) from the room tags the plan index read on the drawings (the commonest pairing)."""
    import plan_index
    path = plan_index._graph_path(project_dir)
    try:
        key = (str(path), path.stat().st_mtime_ns)
    except OSError:
        return {}, {}
    if key in _CACHE:
        return _CACHE[key]
    rooms = (plan_index.graph(project_dir) or {}).get("rooms") or []
    pairs = collections.Counter((re.sub(r"\s+", " ", str(r.get("name") or "")).strip().upper(), str(r.get("tag") or ""))
                                for r in rooms if str(r.get("tag") or "").isdigit())
    by_name, by_number = {}, {}
    for (name, tag), _ in pairs.most_common():
        if name and len(name) >= 3 and name not in by_name:
            by_name[name] = tag
        if name and tag not in by_number:
            by_number[tag] = name
    _CACHE.clear()
    _CACHE[key] = (by_name, by_number)
    return by_name, by_number


def mismatches(text: str, by_name: dict, by_number: dict) -> list[str]:
    """One line per "<NAME> <number>" in text whose number is not the plans' number for that room name."""
    if not by_name:
        return []
    numbers = [int(n) for n in by_number] or [0]
    lo, hi = min(numbers) - 20, max(numbers) + 20
    out = []
    for m in _CELL.finditer(text):
        phrase, number = re.sub(r"\s+", " ", m.group(1)).strip().upper(), m.group(2)
        if not lo <= int(number) <= hi:
            continue
        name = next((n for n in sorted(by_name, key=len, reverse=True)
                     if phrase == n or phrase.endswith(" " + n)), None)
        if not name or by_name[name] == number:
            continue
        there = by_number.get(number)
        line = (f"{phrase} {number}: the floor plans number this room {by_name[name]}"
                + (f" ({number} there is {there})" if there and there != name else "") + ". Name the room by the plans.")
        if line not in out:
            out.append(line)
    return out[:8]


def annotate(value, by_name: dict, by_number: dict):
    """value with every schedule room number that differs from the plans marked in place ("CALL CENTER 109" ->
    "CALL CENTER 109 [plans: room 111]"): a note beside the cell was read past (held-out set 35: the ERV "in Call Center
    109" with room_numbers_differ in the same result)."""
    if isinstance(value, str):
        if not by_name or not _CELL.search(value):
            return value
        out = value
        for m in reversed(list(_CELL.finditer(value))):
            phrase, number = re.sub(r"\s+", " ", m.group(1)).strip().upper(), m.group(2)
            name = next((n for n in sorted(by_name, key=len, reverse=True)
                         if phrase == n or phrase.endswith(" " + n)), None)
            if name and by_name[name] != number and not out[m.end():].startswith(" [plans"):
                out = out[:m.end()] + f" [plans: room {by_name[name]}]" + out[m.end():]
        return out
    if isinstance(value, list):
        return [annotate(v, by_name, by_number) for v in value]
    if isinstance(value, dict):
        return {k: annotate(v, by_name, by_number) for k, v in value.items()}
    return value
