"""Checks on the assistant's answer before it is shown: does it say what the turn's own cited cells say?

Audit 2026-10-22 (DeepSeek, sandbox): the answer's table gave rooms 100 and 101 as CPTT-1 while the same turn's
query_table cited ``100 · FLOOR · RF-1``; other runs printed "—" or "(not returned)" for hardware sets and room names the
turn had cited. The citation chip showed the right value under a reply that said another.

Only what can be checked without guessing is checked: markdown table rows whose first cell is a row key the turn cited,
under a header that names exactly one of that row's cited columns. Prose, headers that could mean two columns, and
cells the schedule leaves blank are not judged.
"""
from __future__ import annotations

import json
import re
from pathlib import Path

# header/column words that carry no meaning for the match; the rest must line up
_STOP = {"CODE", "NO", "NUMBER", "NUM", "THE", "AS", "PRINTED", "ON", "SCHEDULE", "OF", "S"}
_SYNONYM = {"MATERIAL": "MATL", "MAT": "MATL", "HW": "HARDWARE", "HDW": "HARDWARE", "HDWE": "HARDWARE",
            "FLR": "FLOOR", "CLG": "CEILING", "DESCRIPTION": "DESC", "QUANTITY": "QTY"}
_PLACEHOLDER = re.compile(r"^(?:[-–—]+|n/?a|none|not (?:returned|given|shown|read|stated)|unknown|\?+|tbd)$", re.I)


def _words(text: str) -> frozenset:
    out = set()
    for w in re.findall(r"[A-Za-z]+", str(text or "")):
        w = _SYNONYM.get(w.upper(), w.upper())
        if w not in _STOP:
            out.add(w)
    return frozenset(out)


def _bare(text: str) -> str:
    """A cell as compared: no markdown, no parenthetical aside, no spacing, upper case."""
    t = re.sub(r"[*_`]", "", str(text or ""))
    t = re.sub(r"\([^)]*\)", "", t)
    return re.sub(r"\s+", "", t).upper()


_JOINERS = {"AND", "WITH", "W", "OR", "PLUS"}


def _terms(text: str) -> frozenset:
    """A cell's words and codes (RF-1, 3641001.020), upper case, without markdown, asides or joining words."""
    t = re.sub(r"\([^)]*\)", " ", re.sub(r"[*_`]", "", str(text or "")))
    return frozenset(w for w in (x.strip(".-").upper() for x in re.split(r"[\s,;:/+&]+", t)) if w and w not in _JOINERS)


def _tables(md: str) -> list[dict]:
    out, cur = [], None
    for line in (md or "").splitlines():
        s = line.strip()
        if s.startswith("|") and s.count("|") >= 2:
            cells = [c.strip() for c in s.strip("|").split("|")]
            if cur is None:
                cur = {"head": cells, "rows": []}
            elif not all(re.fullmatch(r":?-{2,}:?", c) for c in cells if c):
                cur["rows"].append(cells)
            continue
        if cur is not None:
            out.append(cur)
            cur = None
    if cur is not None:
        out.append(cur)
    return out


def cited_cells(actions: list[dict]) -> dict[str, dict[str, str]]:
    """{row key: {column: text}} from every citation the turn's tools returned (action ``link.citations``)."""
    cells: dict[str, dict[str, str]] = {}
    for a in actions or []:
        if not isinstance(a, dict):
            continue
        for c in ((a.get("link") or {}).get("citations") or []):
            if not isinstance(c, dict) or not c.get("row_key") or not c.get("column"):
                continue
            cells.setdefault(_bare(c["row_key"]), {})[str(c["column"])] = str(c.get("text") or "")
    return cells


def citation_mismatches(reply: str, actions: list[dict]) -> list[dict]:
    """Table cells in ``reply`` that contradict a cell the same turn cited: [{row, column, said, cited}]."""
    cells = cited_cells(actions)
    if not cells:
        return []
    found = []
    for table in _tables(reply):
        heads = [_words(h) for h in table["head"]]
        for row in table["rows"]:
            if not row:
                continue
            cited = cells.get(_bare(row[0]))
            if not cited:
                continue
            for i, head in enumerate(heads[1:], 1):
                if i >= len(row) or not head:
                    continue
                matches = [col for col in cited if (cw := _words(col)) and (head <= cw or cw <= head)]
                if len(matches) != 1:
                    continue           # a header that could mean two columns (or none) is not judged
                col = matches[0]
                truth, said = cited[col].strip(), row[i].strip()
                if not _bare(truth) or _PLACEHOLDER.match(truth) or truth in ("0",):
                    continue           # the schedule leaves it blank: nothing to contradict
                plain = re.sub(r"[*_`]", "", said).strip()
                if not _bare(said) or _PLACEHOLDER.match(re.sub(r"[()]", "", plain).strip()) or _PLACEHOLDER.match(plain):
                    found.append({"row": row[0].strip("* "), "column": col, "said": said or "(blank)", "cited": truth})
                    continue
                if _bare(truth) in _bare(said) or (len(_bare(said)) >= 2 and _bare(said) in _bare(truth)):
                    continue
                if _terms(said) and _terms(said) <= _terms(truth):
                    continue           # the cell's own words reordered or shortened, e.g. labels dropped from a make and model
                found.append({"row": row[0].strip("* "), "column": col, "said": said, "cited": truth})
    return found


def mismatch_note(found: list[dict], limit: int = 12) -> str:
    lines = [f"row {m['row']}, {m['column']}: the cited cell says {m['cited']!r}, your reply says {m['said']!r}"
             for m in found[:limit]]
    more = f" (and {len(found) - limit} more)" if len(found) > limit else ""
    return ("[OpenTakeoff] Before this is shown: your answer contradicts the schedule cells this turn cited — "
            + "; ".join(lines) + more + ". The cited cells are the source. The person has not seen that draft: "
            "write the answer again with those values corrected, as if for the first time (no mention of a correction or "
            "a mis-transcription), keeping everything else; no tool calls needed unless a cell is missing.")


def mismatch_caveat(found: list[dict], limit: int = 6) -> str:
    shown = "; ".join(f"{m['row']} {m['column']}: the schedule says {m['cited']}" for m in found[:limit])
    more = f", and {len(found) - limit} more" if len(found) > limit else ""
    return f"Checked against the cited schedule cells: {len(found)} value(s) above differ from the source — {shown}{more}."


# ── asking the person for what no tool needs (owner 2026-10-28, Office Building) ──────────────────────────────────────────
# "To get PTL-2 above the PWT-1 tile I need the tile height from A261A: tell me the tile height" over a turn whose tools
# listed no such need (wall_finish_takeoff reads the tile height from the interior elevations itself). A reply may ask the
# person for a value (a height, scale, finish, product, count) only when a tool this turn listed it under `needs` /
# `needs_you`; otherwise the draft goes back to the model, like citation_mismatches and unbacked_claims.

_VALUE_WORDS = ("height", "scale", "finish", "product", "count", "size", "width", "length", "thickness", "depth",
                "elevation", "dimension", "quantity", "area", "spacing", "gauge", "rating", "model", "manufacturer")
_ASK = re.compile(r"(?:\btell me\b|\bi(?:'ll| will)? need\b|\bi need you to\b|\b(?:please |can you |could you )?"
                  r"(?:confirm|provide|give me|send me|let me know|share)\b|\bwhat(?:'s| is) the\b[^.?!]*\?)", re.I)


_OFFER = re.compile(r"\bif you(?:'d)? (?:want|like|would|prefer|need)|\bwould you like\b|\bshall i\b|\bwant me to\b|"
                    r"\bshould i\b|\bif (?:that|this) (?:is|looks) (?:wrong|off)\b", re.I)


def _needs_text(actions: list[dict]) -> str:
    out = []
    for a in actions or []:
        res = a.get("result") if isinstance(a, dict) else None
        if not isinstance(res, dict):
            continue
        for key in ("needs", "needs_you"):
            for n in res.get(key) or []:
                out.append(json.dumps(n, default=str) if not isinstance(n, str) else n)
    return " ".join(out).lower()


def asked_for_unneeded(reply: str, actions: list[dict]) -> list[dict]:
    """Sentences of ``reply`` asking the person for a value no tool this turn listed under needs / needs_you:
    [{"said": the sentence, "value": the value word}]."""
    needs = _needs_text(actions)
    found = []
    for sentence in re.split(r"(?<=[.?!])\s+|\n+", str(reply or "")):
        ask = _ASK.search(sentence)
        if not ask or _OFFER.search(sentence):
            continue            # an offer ("let me know if you want the finish schedule exported") asks for nothing
        low = sentence[ask.start():].lower()
        for w in _VALUE_WORDS:
            if re.search(rf"\b{w}s?\b", low) and not re.search(rf"\b{w}", needs):
                found.append({"said": sentence.strip(), "value": w})
                break
    return found


def asked_note(found: list[dict], limit: int = 6) -> str:
    asks = "; ".join(f"{f['said']!r} (the {f['value']})" for f in found[:limit])
    return ("[OpenTakeoff] Before this is shown: your answer asks the person for something no tool this turn said it "
            f"needs — {asks}. Read it from the documents with the tools (the takeoff tools read heights, scales and "
            "finishes from the schedules, RCPs and elevations themselves), or run the tool that reads it; ask the person "
            "only for what a tool lists under needs. The person has not seen that draft: write the answer again as if for "
            "the first time.")


# ── prose claims vs this turn's results (audit 2026-10-27, D3 / plan item 16) ───────────────────────────────────────────
# Office Building A161A: "placed 31 rooms" over a floor_takeoff that proposed 0 and had 31 writes refused; sheet numbers, SF and
# room counts no tool returned. Checked in code, no model and no citations API (Claude and DeepSeek alike): a sheet
# number that is not a sheet of this project, a quantity or count no result, context or person's message holds, and an
# "added / placed / landed" claim when every write receipt of the turn says nothing was written. Only those: what cannot
# be judged without guessing (percentages, money, prose without a number) is left alone.

_NUM = r"\d{1,3}(?:,\d{3})+(?:\.\d+)?|\d+(?:\.\d+)?"
_UNIT = (r"sq\.?\s?ft\.?|square\s+f(?:ee|oo)t|ft²|ft2|sqft|sf|sq\.?\s?yds?\.?|square\s+yards?|sy|lin(?:ear|\.)?\s?f(?:ee)?t\.?"
         r"|lf|cu\.?\s?yds?\.?|cubic\s+yards?|cy|cubic\s+f(?:ee|oo)t|cf|ea|each|squares|gal(?:lons?)?|tons?|m²|m2|sq\.?\s?m|lm")
_QTY = re.compile(rf"(?<![\w.$/#-])(?P<approx>(?:about|approx(?:imately|\.)?|roughly|around|nearly|~)\s*)?(?P<n>{_NUM})"
                  rf"\s?(?P<u>{_UNIT})(?![\w²])", re.I)
_ITEMS = (r"rooms?|spaces?|doors?|windows?|openings?|frames?|outlets?|receptacles?|switch(?:es)?|fixtures?|luminaires?"
          r"|lights?|devices?|jacks?|detectors?|sprinklers?|heads?|diffusers?|registers?|grilles?|toilets?|sinks?|lavatories"
          r"|lavs?|urinals?|stalls?|columns?|footings?|piles?|shapes?|markers?|symbols?|proposals?|panels?|areas")
_COUNT = re.compile(rf"(?<![\w.$/#,-])(?P<n>\d{{1,3}}(?:,\d{{3}})+|\d+)\s+(?:[A-Za-z][\w/-]*\s+){{0,2}}?(?P<what>{_ITEMS})\b",
                    re.I)
# a number that is a label, not a count: "room 108 doors", "level 2 rooms", "sheet 3 fixtures"
_LABEL_BEFORE = re.compile(r"(?:\b(?:rooms?|rm|doors?|sheets?|levels?|floors?|no|number|type|set|unit|phase|area|zone|step)"
                           r"\.?|#)\s*$", re.I)
_SUCCESS = re.compile(r"\b(?:added|placed|landed|proposed|created|drew|drawn|took off|taken off|put)\b", re.I)
_SUCCESS_SCOPE = re.compile(rf"\b(?:canvas|pencil|takeoff|take-off|sheet|plan|{_ITEMS})\b", re.I)
_HEDGE = re.compile(r"\b(?:not|no|nothing|none|never|0|zero|cannot|could|would|will|should|can|may|might|once|if|when|"
                    r"until|refused|failed|neither|nor|without|yet)\b|n't\b", re.I)
# quoted passages (spec and schedule quotes are checked by the spec guard and citation_mismatches), chips, link targets
_QUOTED = re.compile(r"^\s*>.*$|\"[^\"\n]{3,}\"|“[^”\n]{3,}”|\[\[next:.*?\]\]|\]\([^)]*\)|https?://\S+", re.M)
# geometry, ids and timings carry numbers nobody states as quantities: left out, so a made-up 2,340 SF is not "backed"
# by a vertex
_GEOMETRY = frozenset({"points", "vertices", "polygon", "polygons", "bbox", "box", "coords", "coordinates", "x", "y", "at",
                       "px", "path", "geometry", "rings", "ring", "xy", "rect", "center", "centroid", "image",
                       "coverage_image", "png", "data", "hash", "sha256", "seconds", "elapsed_s", "waited_s", "timing",
                       "model_timing", "rev"})
_RECEIPT_INT = frozenset({"proposed_count", "count", "created", "added", "placed", "landed_this_run", "new_shapes",
                          "revised", "applied", "saved", "markers", "shapes"})
_RECEIPT_LIST = frozenset({"proposed", "created", "ids", "shape_ids", "added", "placed", "markers", "shapes", "rooms",
                           "revised", "proposal_ids"})
_NEGATIVE = frozenset({"none_proposed", "none_placed", "still_running", "failed", "error", "needs_scale", "nothing_landed", "timeout",
                       "pending", "refused"})


def _num(text: str) -> float:
    return float(str(text).replace(",", ""))


def _walk(value, nums: list, key: str = "") -> None:
    if key in _GEOMETRY or isinstance(value, bool):
        return
    if isinstance(value, (int, float)):
        nums.append(float(value))
    elif isinstance(value, str):
        nums.extend(_num(m) for m in re.findall(_NUM, value))
    elif isinstance(value, dict):
        for k, v in value.items():
            _walk(v, nums, str(k))
    elif isinstance(value, (list, tuple)):
        nums.append(float(len(value)))      # "31 rooms" is a list of 31
        for v in value:
            _walk(v, nums, key)


def _json(value):
    """A result as data: a JSON string parsed, anything else as given; cut JSON (a projected result) is None."""
    if isinstance(value, str) and value.lstrip()[:1] in ("{", "["):
        import json
        try:
            return json.loads(value)
        except ValueError:
            return None
    return value


def _sheet_key(text: str) -> str:
    return re.sub(r"[\s-]", "", str(text or "")).upper()


def _sheet_shape(key: str):
    """(letters, digit count, letter suffix) of a sheet number: A161A -> ("A", 3, True)."""
    m = re.fullmatch(r"([A-Z]{1,3})\.?(\d+(?:\.\d+)*)([A-Z]{0,2})", key)
    return (m.group(1), len(m.group(2).replace(".", "")), bool(m.group(3))) if m else None


class Evidence:
    """What the turn's results, its context and the person's words hold: numbers, text and the write receipts
    ({tool, json, is_error} of every write the turn made or was handed)."""

    def __init__(self, results=(), texts=(), sheet_nos=(), receipts=()):
        import json
        nums: list = []
        parts = []
        self.doors = []         # doors_windows_takeoff results: counts tied to what they count (door_count_claims)
        for r in results:
            r = _json(r)
            if r is None:
                continue
            if isinstance(r, dict) and isinstance(r.get("doors"), dict) and isinstance(r["doors"].get("groups"), list):
                self.doors.append(r)
            _walk(r, nums)
            parts.append(r if isinstance(r, str) else json.dumps(r, default=str)[:200_000])
        for t in texts:
            t = str(t or "")
            parts.append(t)
            nums.extend(_num(m) for m in re.findall(_NUM, t))
        self.text = _sheet_key(" ".join(parts))
        self.nums = sorted(set(nums))
        self.sheets = {_sheet_key(s) for s in sheet_nos if str(s or "").strip()}
        self.shapes = {s for s in map(_sheet_shape, self.sheets) if s}
        self.prefixes = sorted({s[0] for s in self.shapes}, key=len, reverse=True)
        self.receipts = [r for r in receipts if isinstance(r, dict)]

    def holds(self, n: float, places: int, approx: bool = False) -> bool:
        """``n`` (written to ``places`` decimals) is a value the evidence holds, rounded or cut to those places."""
        import bisect
        tol = max(abs(n) * 0.05, 0.5) if approx else 0.5 * 10 ** -places + 1e-9
        i = bisect.bisect_left(self.nums, n - tol)
        if i < len(self.nums) and self.nums[i] <= n + tol:
            return True
        step = 10 ** -places     # cut, not rounded: 2,340.9 given as 2,340
        j = bisect.bisect_left(self.nums, n)
        return j < len(self.nums) and self.nums[j] < n + step

    def written(self) -> tuple:
        """(anything written, why not for each receipt that wrote nothing, the counts the writes report)."""
        wrote, why, counts = False, [], set()
        for r in self.receipts:
            data = r.get("json") if isinstance(r.get("json"), dict) else {}
            status = str(data.get("status") or "")
            n = data.get("proposed_count")
            refused, errors = (len(v) if isinstance(v, list) else int(bool(v)) for v in (data.get("refused"), data.get("errors")))
            if r.get("is_error") or status in _NEGATIVE or n == 0 or (n is None and (refused or errors) and not data.get("ok")):
                bits = [f"status {status}" if status else "", "error" if r.get("is_error") else "",
                        f"proposed_count {n}" if n is not None else "", f"{refused} refused" if refused else "",
                        f"{errors} errors" if errors else ""]
                why.append(f"{r.get('tool') or 'a write'}: " + ", ".join(b for b in bits if b))
                continue
            wrote = True
            _receipt_counts(data, counts)
        return wrote, why, counts


def _receipt_counts(value, counts: set) -> None:
    if isinstance(value, dict):
        for k, v in value.items():
            if k in _RECEIPT_INT and isinstance(v, (int, float)) and not isinstance(v, bool):
                counts.add(float(v))
            if k in _RECEIPT_LIST and isinstance(v, list):
                counts.add(float(len(v)))
            if k == "proposed" and isinstance(v, list):     # floor_takeoff: rooms under each finish
                counts.add(float(sum(len(p.get("rooms") or []) for p in v if isinstance(p, dict))))
            _receipt_counts(v, counts)
    elif isinstance(value, list):
        for v in value:
            _receipt_counts(v, counts)


_CONVERT = {"sy": (("sf", 9.0),), "cy": (("cf", 27.0),), "sq": (("sf", 100.0),)}   # stated unit -> (unit a result gives, factor)


def _family(unit: str) -> str:
    u = re.sub(r"[^a-z]", "", (unit or "").lower())
    if u.startswith(("sqy", "squarey", "sy")):
        return "sy"
    if u.startswith(("cuy", "cubicy", "cy")):
        return "cy"
    if u == "squares":
        return "sq"
    if u.startswith(("sqf", "squaref", "ft", "sf")):
        return "sf"
    if u.startswith(("lin", "lf", "lm")):
        return "lf"
    return u


def _prose(reply: str) -> str:
    """The reply as judged: quoted passages, link targets and chips blanked (same length, so positions line up)."""
    return _QUOTED.sub(lambda m: " " * len(m.group(0)), reply or "")


def unbacked_claims(reply: str, ev: Evidence) -> list[dict]:
    """Statements in ``reply`` this turn's evidence does not back: [{kind, said, why}], each once, in reply order."""
    text = _prose(reply)
    found, seen, spans = [], set(), []

    def flag(kind, said, why):
        if (kind, said.lower()) not in seen:
            seen.add((kind, said.lower()))
            found.append({"kind": kind, "said": said, "why": why})

    if ev.prefixes:
        # only tokens shaped like this project's own sheet numbers (A161A: one to three letters, three digits, a letter)
        bare = {s.replace(".", "") for s in ev.sheets}
        pat = re.compile(r"(?<![\w.-])(?:" + "|".join(map(re.escape, ev.prefixes)) + r")[-.\s]?\d+(?:\.\d+)*[A-Z]{0,2}(?![\w-])")
        for m in pat.finditer(text):
            key = _sheet_key(m.group(0))
            if key in ev.sheets or key.replace(".", "") in bare or _sheet_shape(key) not in ev.shapes or key in ev.text:
                continue
            flag("sheet", m.group(0), "not a sheet in this project")
    backed: dict = {}       # unit family -> the backed quantities stated so far, for a total the reply adds up itself
    for m in _QTY.finditer(text):
        raw = m.group("n")
        spans.append(m.span())
        n, places, unit = _num(raw), len(raw.split(".")[1]) if "." in raw else 0, _family(m.group("u"))
        if not n:
            continue
        # held as given, as a unit conversion of a held value (SY from SF, CY from CF, roofing squares from SF), or as
        # the sum of the backed quantities of that unit the reply listed before it: arithmetic checked, not trusted
        if (ev.holds(n, places, bool(m.group("approx")))
                or any(ev.holds(n * f, max(places - 2, 0), True)
                       or any(abs(b - n * f) <= 0.01 * b for b in backed.get(base, ()))
                       for base, f in _CONVERT.get(unit, ()))
                or (len(backed.get(unit, ())) >= 2 and abs(sum(backed[unit]) - n) <= max(0.5 * 10 ** -places, 0.005 * n))):
            backed.setdefault(unit, []).append(n)
            if len(backed[unit]) >= 3 and abs(sum(backed[unit][:-1]) - n) <= max(0.5 * 10 ** -places, 0.005 * n):
                backed[unit] = [n]     # a total: the next list adds up from here
            continue
        flag("quantity", m.group(0).strip(), "no result this turn holds this quantity")
    for m in _COUNT.finditer(text):
        n = _num(m.group("n"))
        if n <= 1 or any(a <= m.start() < b for a, b in spans) or _LABEL_BEFORE.search(text[:m.start()]):
            continue
        if not ev.holds(n, 0):
            flag("count", m.group(0).strip(), "no result this turn holds this count")
    for said, why in door_count_claims(reply, text, ev):
        flag("count", said, why)
    if ev.receipts:
        wrote, why, counts = ev.written()
        for sentence in re.split(r"(?<=[.!?;])\s+|\n+", text):
            verb = _SUCCESS.search(sentence)
            if not verb or not _SUCCESS_SCOPE.search(sentence):
                continue
            # "nothing was placed", "placed 0 rooms", "will be added once you accept": not a claim that it was written
            if _HEDGE.search(sentence[:verb.end()] + " " + " ".join(sentence[verb.end():].split()[:3])):
                continue
            said = " ".join(sentence.strip().strip("*_").split())[:120]
            claimed = _COUNT.search(sentence)
            if not wrote:
                flag("success", said, "this turn's writes report nothing written (" + "; ".join(why[:3]) + ")")
            elif claimed and counts and _num(claimed.group("n")) not in counts:
                flag("success", said, "the count is not what this turn's writes report")
    return found


# "Set 1 — 2 doors", "hardware set 4: 8 doors": a door count said of one hardware set
_SET_DOORS = re.compile(r"(?<![\w-])(?:hardware\s+|hdwr?\.?\s+|hw\s+)?set\s*#?\s*(?P<set>[A-Z]{0,2}\d{1,3}(?:\.\d)?[A-Z]?)\b"
                        r"[^\n|.;(]{0,30}?(?<![\w.'\"-])(?P<n>\d{1,4})\s+(?:doors?|leaves|openings?)\b", re.I)


def _size_key(text: str) -> str:
    return re.sub(r"[\s\"'″′xX×-]", "", str(text or "")).upper()


def door_count_claims(reply: str, prose: str, ev: Evidence) -> list[tuple]:
    """A door count the reply ties to a hardware set or a door type that the turn's doors takeoff counts otherwise:
    [(said, why)]. Evidence.holds only asks whether a number occurs anywhere in the results, and a doors result holds
    every small number: live 2026-10-29, a bank renovation's reply said "Set 1 — 2 doors (E100, E101)" where the
    takeoff put 3 doors on set 1 (100E is listed twice), and nothing flagged it. Judged only where the reply names the
    set, or the type (and size, where its table gives one), and the takeoff counts that exact set or type; window types
    and anything the takeoff does not name are left alone."""
    if not ev.doors:
        return []
    import hardware_sets
    d = ev.doors[-1]
    sets, types, sized = {}, {}, {}
    for s in (d.get("hardware") or {}).get("sets") or []:
        if isinstance(s, dict) and isinstance(s.get("doors"), int):
            sets[hardware_sets.norm_set(str(s.get("set")))] = s["doors"]
    for g in d["doors"]["groups"]:
        if not isinstance(g, dict) or not isinstance(g.get("count"), int):
            continue
        t = _bare(g.get("type"))
        types[t] = types.get(t, 0) + g["count"]
        k = (t, _size_key(g.get("size")))
        sized[k] = sized.get(k, 0) + g["count"]
        if not sets:
            for k2, n in (g.get("hardware_sets") or {}).items():
                key = hardware_sets.norm_set(str(k2))
                sets[key] = sets.get(key, 0) + int(n)
    windows = {_bare(t.get("type")) for t in (d.get("windows") or {}).get("types") or [] if isinstance(t, dict)}
    out = []
    for m in _SET_DOORS.finditer(prose):
        key, n = hardware_sets.norm_set(m.group("set")), int(m.group("n"))
        if key in sets and n != sets[key]:
            out.append((m.group(0).strip(), f"the takeoff puts {sets[key]} doors on hardware set {m.group('set')}"))
    for tb in _tables(reply):
        head = [_words(h) for h in tb["head"]]
        ti = next((i for i, w in enumerate(head) if "TYPE" in w and not w & {"FRAME", "HARDWARE", "GLASS", "PANEL2"}), None)
        qi = next((i for i, w in enumerate(head) if w & {"QTY", "COUNT", "DOORS", "EA"}), None)
        si = next((i for i, w in enumerate(head) if "SIZE" in w), None)
        if ti is None or qi is None:
            continue
        for row in tb["rows"]:
            if max(ti, qi) >= len(row):
                continue
            t, q = _bare(row[ti]), re.match(r"\s*\**(\d{1,4})\b", row[qi])
            if not q or t not in types or t in windows:
                continue
            n = int(q.group(1))
            if si is not None and si < len(row):
                want = sized.get((t, _size_key(row[si])))
                what = f"type {row[ti].strip()} at {row[si].strip()}"
            else:
                want, what = types[t], f"type {row[ti].strip()}"
            if want is not None and n != want:
                out.append((f"{row[ti].strip()} | {row[qi].strip()}", f"the takeoff counts {want} doors of {what}"))
    return out


def claims_note(found: list[dict], limit: int = 10) -> str:
    items = "; ".join(f"{f['said']!r} ({f['why']})" for f in found[:limit])
    more = f" (and {len(found) - limit} more)" if len(found) > limit else ""
    return ("[OpenTakeoff] Before this is shown: these statements are not backed by this turn's results: " + items + more
            + ". Correct them from the results you have, or say plainly that you could not confirm them; keep everything "
            "else. The person has not seen that draft: write the answer again as if for the first time (no mention of a "
            "correction). Call a tool only if you need a result you do not have.")


def claims_caveat(found: list[dict], limit: int = 6) -> str:
    items = "; ".join(f"'{f['said']}'" if f["kind"] == "success" else f["said"] for f in found[:limit])
    more = f"; and {len(found) - limit} more" if len(found) > limit else ""
    return f"_Not confirmed by this turn's results: {items}{more}._"


def claims_event(found: list[dict], **extra) -> dict:
    """The structured per-turn record (log line and trace event) for later evals."""
    kinds: dict = {}
    for f in found:
        kinds[f["kind"]] = kinds.get(f["kind"], 0) + 1
    return {"flags": len(found), "kinds": kinds, "said": [f["said"] for f in found[:10]], **extra}


# ── absence claims vs the set's own text (2026-10-28) ───────────────────────────────────────────────────────────────────
# The most damaging failure class across the live rounds: the reply says "no X is specified / the set doesn't name X /
# X isn't in the record / not uploaded / the only X is Y" while the set prints X (a schedule row, a detail callout, a spec
# clause, a general note). Checked in code for every set and trade: each absence claim's subject is searched with the
# bounded full-text search (agent_v2.textsearch) and in this turn's tool results; a passage that prints the subject
# (every distinctive word or mark of it) contradicts the claim. A claim with no such passage stands; a document the set
# only refers to ("see the geotechnical report") does not contradict "the report is not uploaded"; a sheet is judged
# against the record's sheet inventory (uploaded sheets vs the drawing index). At most MAX_ABSENCE_CLAIMS per reply.

MAX_ABSENCE_CLAIMS = 3
ABSENCE_PASSAGES = 3          # passages quoted per contradicted claim

_PART = (r"specified|stated|listed|named|printed|provided|included|uploaded|shown|given|called\s+(?:out|for)|noted|"
         r"indicated|identified|defined|scheduled|detailed|label(?:l)?ed|tagged|documented|found|mentioned|referenced|"
         r"covered|described|depicted|drawn|attached|keyed|designated|spec(?:c)?ed|present|available|addressed|"
         r"located|visible|filled\s+(?:in|out)|established|set\s+out|spelled\s+out|called\s+up")
_BASE = (r"specify|state|list|name|print|provide|include|show|give|call\s+(?:out|for)|note|indicate|identify|define|"
         r"schedule|detail|label|tag|document|mention|reference|cover|contain|have|describe|depict|carry|address|"
         r"designate|spec|say|tell|locate|draw|dimension|pin\s+down|establish|set\s+out|spell\s+out|key|cite|set|fix|tie|link|assign|require|connect")
# "draws or dimensions": coordinated claim verbs
_BASE_OR = r"(?:" + _BASE + r")(?:e?s)?(?:\s*(?:,|or|and|nor)\s+(?:" + _BASE + r"))*"
_PLACE_NOUN = (r"(?:(?:uploaded|indexed|drawing|project|contract|bid|construction|general|door|finish|hardware|fixture|"
               r"equipment|room|plumbing|electrical|mechanical|structural|civil|architectural|fire\s+protection|lighting|"
               r"panel|window|sheet|spec(?:ification)?|whole|entire|full)\s+)*"
               r"(?:set|drawings?|plans?|sheets?|documents?|docs|record|specs?|specifications?|project\s+manual|"
               r"manual|schedules?|index|files?|pages?|notes|details?|legends?|results?|text|package|sections?|"
               r"submittals?|book|passages?|entr(?:y|ies)|callouts?)")
_SHEET_TOKEN = r"(?<![\w/-])(?:[A-Z]{1,3}-?\d{3}(?:\.\d{1,2})?[A-Z]?|[A-Z]{1,2}-?\d\.\d{1,2}[A-Z]?)(?![\w-])"
_PLACE = (r"(?:(?:in|on|within|across|from|among|throughout|anywhere\s+(?:in|on)|part\s+of)\s+(?:the\s+|this\s+|any\s+|"
          r"these\s+|those\s+|either\s+|our\s+|your\s+)?" + _PLACE_NOUN + r"\b|(?:in|on)\s+(?:sheet\s+)?" + _SHEET_TOKEN + ")")
_NEG_AUX = r"(?:is|are|was|were|has\s+been|have\s+been)(?:n't|\s+not|\s+never)(?:\s+been)?(?:\s+\w+ly)?"
_DOC_SUBJ = r"(?:" + _PLACE_NOUN + r"|" + _SHEET_TOKEN + r")"
# "the J-hook detail on T5.02 (p.65) is marked NTS and prints no spacing": the sheet and a coordinated verb between
_DOC_QUAL = (r"(?:\s+(?:on|in)\s+(?:sheet\s+)?" + _SHEET_TOKEN + r")?(?:\s*\([^()\n]{0,140}\))?"
             r"(?:\s+(?:is|are)\s+[^.;:!?\n]{0,80}?\s+and)?"
             # "the set specifies a camera detail but draws no camera locations": the second verb's subject is the set
             r"(?:\s+[a-z]+s\s+[^.;:!?\n]{0,90}?,?\s+(?:but|and|yet)(?:\s+(?:it|they))?)?")
# "no lighting work", "no plumbing scope": a trade's work as the subject
_TRADE_WORK = re.compile(r"^\s*(?P<trade>lighting|electrical|electric|plumbing|mechanical|hvac|structural|civil|landscape|"
                         r"landscaping|fire\s+alarm|fire\s+protection|sprinkler|roofing|flooring|painting|ceiling|millwork|"
                         r"casework|demolition|data|telecom|low\s+voltage|security|site|paving|concrete|masonry|glazing)\s+"
                         r"(?:work|scope|changes?|modifications?|alterations?|upgrades?|revisions?)\b", re.I)
_WORK_VERB = re.compile(r"\b(?:REWIRE[DS]?|RE-?WIRED|RELOCAT\w*|REPLAC\w*|NEW\b|INSTALL\w*|PROVIDE[DS]?|REMOV\w*|DEMO\w*|"
                        r"RECONNECT\w*|EXTEND\w*|MODIF\w*|UPGRAD\w*|PATCH\w*|REPAIR\w*|ADD\b|ADDED)\b")
_ABS_PATTERNS = [
    # the set / schedule / A-501 doesn't name X; the plans never call out X
    ("doc", re.compile(r"(?P<doc>\b(?:the\s+|this\s+|that\s+|these\s+|our\s+)?" + _DOC_SUBJ + _DOC_QUAL + r")\s+(?:(?:does|do|did)"
                       r"(?:n't|\s+not)|never|nowhere)\s+(?:\w+ly\s+)?(?P<verb>" + _BASE + r")s?\b\s+(?P<subj>[^.;:!?,\n—–]{2,90})",
                       re.I)),
    # what the section does not state: X, Y and Z / what none of it states: X (the colon cleft)
    ("cleft", re.compile(r"\bwhat\s+(?P<doc>(?:none\s+of\s+(?:it|them|these|those)|nothing(?:\s+here)?|(?:the\s+|this\s+|that\s+)?"
                         + _DOC_SUBJ + r"(?:'s\s+\w+)?))\s+(?:(?:does|do|did)(?:n't|\s+not)\s+(?:\w+ly\s+)?(?P<verb>" + _BASE
                         + r")|(?P<verb2>" + _BASE + r")(?:e?s)?)\s*:\s*(?P<subj>[^.;!?\n]{2,160})", re.I)),
    # CPT-3A itself has no legend colour line: a mark's own property absent
    ("mark", re.compile(r"(?<![\w/-])(?P<mark>[A-Z]{1,4}-?\d{1,3}[A-Z]?)\s+(?:itself\s+)?(?:has|carries|shows|lists|gets)\s+no\s+"
                        r"(?P<subj>[^.;:!?,\n—–]{2,80})")),
    # what the set's text does not give is X (the cleft form)
    ("doc", re.compile(r"\bwhat\s+(?P<doc>(?:the\s+|this\s+)?" + _DOC_SUBJ + r"(?:'s\s+\w+)?)\s+(?:does|do)(?:n't|\s+not)\s+"
                       r"(?:\w+ly\s+)?(?P<verb>" + _BASE + r")\s+(?:is|are|was|were)\s+(?P<subj>[^.;:!?,\n—–]{2,90})", re.I)),
    # nothing in the set shows X; none of the sheets list X
    ("doc", re.compile(r"(?P<doc>\b(?:nothing(?:\s+(?:that|which))?|none\s+of\s+(?:the|these|those|its|their|our|any)\s+" + _PLACE_NOUN + r")(?:\s+(?:in|on)\s+(?:the\s+|this\s+|"
                       r"these\s+|those\s+)?" + _PLACE_NOUN + r"|\s+(?:in|on)\s+(?:it|them|there)|\s+(?:here|there))?)"
                       r"(?:\s*\([^()\n]{0,140}\))?\s+"      # "nothing in the indexed text (396 rows, 206 notes) mentions X"
                       r"(?:\w+ly\s+)?(?P<verb>" + _BASE_OR + r")(?:e?s)?\b\s+(?P<subj>[^.;:!?,\n—–]{2,90})", re.I)),
    # neither the drawings nor the manual state X
    ("doc", re.compile(r"\bneither\s+(?P<doc>(?:the\s+|this\s+)?" + _DOC_SUBJ + r")\s+nor\s+(?:the\s+|this\s+)?" + _DOC_SUBJ
                       + r"\s+(?:\w+ly\s+)?(?P<verb>" + _BASE_OR + r")(?:e?s)?\b\s+(?P<subj>[^.;:!?,\n—–]{2,90})", re.I)),
    # the set says nothing about X; the sheets show nothing on X
    ("doc", re.compile(r"(?P<doc>\b(?:the\s+|this\s+|these\s+)?" + _DOC_SUBJ + r")\s+(?:\w+ly\s+)?(?P<verb>says?|shows?|"
                       r"states?|gives?|tells?(?:\s+you)?|lists?|specif(?:y|ies)|covers?)\s+nothing\s+(?:at\s+all\s+)?"
                       r"(?:about|on|regarding|concerning|of|as\s+to)\s+(?P<subj>[^.;:!?,\n—–]{2,90})", re.I)),
    # the schedule has no X; A-501 shows no X
    ("doc", re.compile(r"(?P<doc>\b(?:the\s+|this\s+)?" + _DOC_SUBJ + _DOC_QUAL + r")\s+(?P<verb>has|have|holds?|contains?|includes?|"
                       r"shows?|lists?|names?|gives?|prints?|carries|specifies|draws?|dimensions?|locates?|tags?|marks?|details?|indicates?|calls\s+out|identifies)\s+no\s+(?P<subj>[^.;:!?,\n—–]{2,90})", re.I)),
    # no result / no sheet names X
    ("doc", re.compile(r"(?P<doc>\bno\s+" + _PLACE_NOUN + r"(?:\s+(?:in|on|of|from|across|within)\s+(?:the\s+|this\s+|any\s+)?"
                       r"(?:\w+\s+){0,2}?" + _PLACE_NOUN + r")?)\s+(?P<verb>" + _BASE + r")(?:e?s)?\b\s+(?P<subj>[^.;:!?,\n—–]{2,90})",
                       re.I)),
    # I couldn't find X
    ("find", re.compile(r"\b(?:I|we)\s+(?:could\s+not|couldn't|can't|cannot|did\s+not|didn't|was\s+unable\s+to|"
                        r"wasn't\s+able\s+to|were\s+unable\s+to)\s+(?P<verb>find|locate|see|identify)\s+(?P<subj>"
                        r"[^.;:!?,\n—–]{2,90})", re.I)),
    # X is left blank / are blank / is left open / is TBD / to be determined / not filled in
    ("blank", re.compile(r"(?P<pre>[^.;:!?\n]{2,140}?)\s+(?:is|are|was|were|has\s+been|have\s+been)\s+(?:(?:still|currently|"
                         r"simply|all|both|just|entirely)\s+)?(?:(?:left|shown|printed|marked)\s+(?P<verb>blank|empty|open|"
                         r"unfilled|tbd|t\.b\.d\.?)|(?P<verb2>blank|tbd|t\.b\.d\.?|to\s+be\s+(?:determined|confirmed)|"
                         r"unspecified|undefined|unfilled|not\s+(?:yet\s+)?filled\s+(?:in|out)|not\s+yet\s+(?:given|specified|"
                         r"determined)))(?!\w)", re.I)),
    # X is not specified / isn't in the record / is missing from the set / doesn't appear on A-501
    ("after", re.compile(r"(?P<pre>[^.;:!?\n]{2,140}?)\s+(?:" + _NEG_AUX + r"\s+(?P<verb>" + _PLACE + r"|" + _PART
                         + r")|(?:is|are)\s+(?P<verb2>missing|absent|nowhere)\b|(?:does|do)(?:n't|\s+not)\s+(?P<verb3>"
                         r"appear|exist|show\s+up|turn\s+up))", re.I)),
    # there is no X (specified / in the set)
    ("no", re.compile(r"(?<![\w'])\bno\s+(?P<subj>[^.;:!?,\n—–]{2,90})", re.I)),
]
# the rest of a coordinated "no" list up to the claim's verb: ", B, C or D" before "are printed"
_NO_LIST = re.compile(r"(?P<list>(?:\s*,\s*(?!(?:but|so|because|since|which|while|though)\b)[^,.;:!?\n]{2,60}?){1,8}?"
                      r"(?:\s*,?\s+(?:or|and|nor)\s+[^,.;:!?\n]{2,60}?)?)(?=\s+(?:(?:is|are|was|were|has\s+been|have\s+been|"
                      r"appears?|seems?)\s+(?:\w+ly\s+)?(?:been\s+)?(?:" + _PART + r")\b|(?:prints?|appears?|shows?\s+up|"
                      r"exists?|turns?\s+up)\b))", re.I)
_LABEL = re.compile(r"^\s*(?:[-*•]\s+|\d+[.)]\s+)?\**(?P<subj>[A-Za-z][^:*\n|]{2,60}?)\**\s*[:–—]\s*\**\s*(?P<verb>none|not\s+"
                    r"(?:" + _PART + r")|no\s+\w+\s+(?:" + _PART + r"))\b", re.I)
_CELL_ABSENT = re.compile(r"^\**\s*(?:none(?:\s+(?:" + _PART + r"))?|not\s+(?:" + _PART + r")|no\s+\w+(?:\s+(?:" + _PART
                          + r"))?)(?:\s+(?:in|on)\b.*)?\s*\**$", re.I)
_ONLY = re.compile(r"\bthe\s+only\s+(?P<subj>[^.;:!?,\n—–]{2,60}?)\s+(?:(?:shown\s+|scheduled\s+|listed\s+|called\s+out\s+)?"
                   r"(?:on|in|for|at)\s+(?P<place>[^.;:!?,\n—–]{1,40}?)\s+)?(?:is|are|was|were)\s+(?:the\s+|a\s+|an\s+)?"
                   r"(?P<val>[^.;:!?,(\n]{1,60})", re.I)
_ONLY_MARK = re.compile(r"\bonly\s+(?P<val>[A-Z]{1,5}-?\d{1,3}[A-Z]?)\s+(?:is|are)\s+(?:" + _PART + r")")
_PART_WORDS = frozenset(w for w in re.sub(r"\\s\+|\(\?:|\)\??|\?", " ", _PART).replace("|", " ").split()
                        if w.isalpha() and w not in ("for", "out"))
# words that end the claimed-absent noun phrase
_NP_END = frozenset("""
is are was were be been being has have had appears appear exists exist does do did on in at within anywhere across
from by that which who whom whose so because since than but nor though although while unless until here there
nowhere either yet itself themselves anymore when where if as per whatever — – - out
""".split()) | _PART_WORDS
_NP_LEAD = frozenset("""
the a an any its their this that these those specific particular separate actual explicit such dedicated individual
also however but so currently still even further additional clear clearly obvious single what which how whether who
explicitly specifically separately directly formal written printed own you us me
""".split())
_NP_TAIL = frozenset("anywhere at all either itself here there yet explicitly specifically separately directly listed "
                     "is are was were trigger triggers requirement requirements condition conditions rule rules "
                     "case cases criteria".split())
_NOT_A_SUBJECT = frozenset("""
longer more need change changes way problem problems issue issues worries further doubt one tool tools call calls card
cards action actions matter guarantee sign idea reason write writes question questions conflict conflicts discrepancy
discrepancies response answer guess others mention evidence confirmation result results record
""".split())
_WRAPPER = re.compile(r"^(?:(?:any|a|an|the)\s+)?(?:separate\s+|dedicated\s+|specific\s+|explicit\s+)?(?P<w>schedules?|"
                      r"specs?|specifications?|spec\s+sections?|sections?|details?|information|info|data|callouts?|"
                      r"call-outs?|notes?|mentions?|indications?|references?|entries|entry|listings?|designations?|"
                      r"requirements?|values?)\s+(?:for|of|on|about|covering|regarding|to|naming)\s+(?P<rest>.+)$", re.I)
_DOC_NOUNS = frozenset(("report", "reports", "survey", "study", "studies", "calculation", "calculations", "calcs", "letter",
                        "narrative", "assessment", "evaluation", "investigation", "permit", "addendum", "addenda",
                        "bulletin", "manual", "book", "submittal", "submittals", "analysis", "certificate", "plat",
                        "appendix", "exhibit"))
_PRESENCE = re.compile(r"\b(?:upload\w*|includ\w*|attach\w*|provided|available|present|bound|part\s+of|in\s+(?:the|this|"
                       r"our|your)\s+(?:uploaded\s+|bid\s+|drawing\s+)?(?:set|files?|documents?|package|record|project|"
                       r"drawings|upload))\b", re.I)
_INDEX_WORDS = re.compile(r"\b(?:drawing|sheet)\s+(?:index|list)\b|\bindex\b|\blist\s+of\s+drawings\b", re.I)
_PROPERTY_ALIASES = {"manufacturer": ("MFR", "MFG", "MANUF", "MAKE", "BASIS OF DESIGN"), "model": ("MODEL", "CAT", "CATALOG"),
                     "make": ("MFR", "MANUFACTURER"), "maker": ("MFR", "MANUFACTURER"), "color": ("COLOUR",),
                     "threshold": ("THRESH",), "dishwasher": ("DW",)}
_DISCIPLINE_OF = {"plumbing": "plumbing", "electrical": "electrical", "electric": "electrical", "mechanical": "mechanical",
                  "hvac": "mechanical", "structural": "structural", "civil": "civil", "landscape": "landscape",
                  "architectural": "architectural"}
_SHEETISH = frozenset("sheet sheets drawing drawings plan plans page pages set series discipline".split())
_NEG_BEFORE = re.compile(r"\b(?:no|not|none|without|omit\w*|n\.?i\.?c)\W+(?:\w+\W+){0,2}$", re.I)
# a passage that prints the subject only to say it is absent: "SPRINKLER SYSTEM NOT REQUIRED", "DISHWASHER - N.I.C."
_NEG_AFTER = re.compile(r"[\w-]*\W*(?:[\w-]+\W+){0,2}?(?:not(?!\s+(?:to|less|more|greater|over|under|exceed\w*|be)\b)|none|n/a|"
                        r"n\.i\.c\.?|nic|tbd|t\.b\.d|to\s+be\s+determined)\b", re.I)
_NEG_AFTER_GLUED = re.compile(r"[A-Z0-9]{0,14}?(?:NOTREQUIRED|NOTUSED|NOTINCONTRACT|NOTINCLUDED|NOTAPPLICABLE|NOTPROVIDED|"
                              r"NONE|N/A|NIC(?![A-Z]))", re.I)
_ONLY_STOP = frozenset("""
THE A AN ALL EACH ANY NEW EXISTING EXIST TYPICAL TYP SEE PER AND OR WITH FOR OF TO AT IN ON BY PROVIDE PROVIDED INSTALL
INSTALLED LOCATE LOCATED RELOCATE RELOCATED REMOVE REMOVED REPLACE REPLACED NO NOT NUMBER QTY TOTAL SPARE SPARES FURNISH
MOUNT MOUNTED PROTECT ADJUST ALIGN CENTER CENTERED LOCATION LOCATIONS ADDITIONAL OTHER SIMILAR SAME SUCH ONE TWO THREE
FOUR SHALL BE ARE IS AS FROM INTO OVER UNDER ABOVE BELOW ONLY ALSO WHERE WHEN THAT THIS THESE THOSE USE USED
""".split())

# ── claim forms and subject parts (2026-10-28, round 4) ──────────────────────────────────────────────────────────────
# "nothing in it says what the grid may carry": the subject is the clause after the wh-word, its noun phrase (the
# grid) plus what is said of it (carry), searched as the thing and a word of the predicate's family (support, attach).
_WH = re.compile(r"^\s*(?:(?:you|us|me)\s+)?(?:exactly\s+|precisely\s+)?(?P<wh>what|which|how(?:\s+(?:much|many|far|high|"
                 r"deep|thick|big|wide|heavy|long|large))?|whether|if|where|when)\s+(?P<rest>.+)$", re.I)
_AUX = frozenset("may can could must should will would shall might is are was were be gets get got needs need does do "
                 "did".split())
_PRONOUN = frozenset("it its they them this that these those he she".split())
_SUPPORT_FAMILY = (r"CARR(?:Y|IES|IED|YING)|SUPPORT\w*|ATTACH\w*|HANG\w*|HUNG|HANGER\w*|SUSPEND\w*|SUSPENSION|LOAD\w*|"
                   r"WEIGHT\w*|BEAR\w*|\d+(?:\.\d+)?\s*(?:LBS?|#|PSF|PLF|KIPS?)\b")
_ATTACH_FAMILY = (r"ATTACH\w*|MOUNT\w*|FASTEN\w*|ANCHOR\w*|SECUR\w*|BOLT\w*|SCREW\w*|BLOCKING|BACKING|WELD\w*|"
                  r"CONNECT\w*|FIX(?:ED)?\s+TO|SUPPORT\w*")
_PREDICATE_FAMILY = {"carry": _SUPPORT_FAMILY, "support": _SUPPORT_FAMILY, "hold": _SUPPORT_FAMILY,
                     "bear": _SUPPORT_FAMILY, "take": _SUPPORT_FAMILY, "hang": _SUPPORT_FAMILY, "suspend": _SUPPORT_FAMILY,
                     "attach": _ATTACH_FAMILY, "mount": _ATTACH_FAMILY, "anchor": _ATTACH_FAMILY, "fasten": _ATTACH_FAMILY,
                     "connect": _ATTACH_FAMILY, "secure": _ATTACH_FAMILY, "fix": _ATTACH_FAMILY}
# "the set only tells you the ceiling grid layout; nothing says what the grid may carry": the exclusivity names the thing
_ONLY_TELLS = re.compile(r"\bonly\s+(?:really\s+)?(?:tells?|shows?|gives?|says|states?|lists?|covers?|indicates?|"
                         r"specif(?:y|ies)|names?|prints?)\s+(?:you\s+|us\s+)?(?P<y>[^.;:!?\n]{2,90})|\b(?:tells?|shows?|"
                         r"gives?|says|states?|lists?|covers?|names?|prints?)\s+(?:you\s+|us\s+)?only\s+(?P<y2>"
                         r"[^.;:!?\n]{2,90})", re.I)
_ASPECT = frozenset("layout layouts location locations extent extents arrangement pattern patterns spacing general overall "
                    "configuration outline footprint plan plans position positions".split())
_FILLER = frozenset("nothing anything something everything none given says shows states tells covers notes yet still "
                    "only set either neither whether".split())
# property words of a thing ("range hood model", "working-space dimension", "joist sizes"): the passage must print the
# thing; the property counts when printed or when the passage prints a value of its kind near the thing
_DIM_VALUE = (r"\d+(?:\.\d+)?\s*(?:\"|”|''|IN\b\.?|INCH(?:ES)?\b|'|FT\b\.?|FEET\b|MM\b|CM\b)|\d+'\s*-?\s*\d+|"
              r"\b\d+(?:\.\d+)?\s*[X×]\s*\d+|\b\d+\s+\d+/\d+\b|\bW\d+\s*X\s*\d+|#\d+\b|\b\d+\s*GA\b")
_MODEL_VALUE = r"(?<![A-Z0-9-])(?=(?:[A-Z0-9-]*\d){2})(?=(?:[A-Z0-9-]*[A-Z]){2})[A-Z0-9][A-Z0-9-]{3,}(?![A-Z0-9-])"
_RATING_VALUE = (r"\b\d+(?:\.\d+)?\s*-?\s*(?:HR|HRS|HOURS?|MIN|MINUTES?)\b|\b(?:STC|NRC|IIC|CAC|SEER2?|EER|AFUE|NEMA|UL|"
                 r"KAIC|AIC)\s*-?\s*[A-Z0-9][\w.]*|\bR\s*-\s*\d+|\b\d[\d,]*\s*(?:KAIC|AIC|AMPS?|A|V|VOLTS?|KVA|KW|PSI|PSF|"
                 r"MPH|HP|CFM|GPM|MBH|BTUH?)\b")
_LOAD_VALUE = (r"\b\d[\d,]*(?:\.\d+)?\s*(?:LBS?\b|#|PSF\b|PLF\b|KIPS?\b|PSI\b|LB/SF|LB/FT|GAL(?:LONS?)?\b|GPM\b|CFM\b|"
               r"MBH\b|BTUH?\b|TONS?\b|KW\b|KVA\b|AMPS?\b)")
_DETAIL_VALUE = r"\bDETAILS?\b|\b\d{1,2}\s*/\s*[A-Z]{1,2}-?\d{1,3}"
_SUPPLY_VALUE = (r"\bBY\s+(?:THE\s+)?(?:OWNER|OTHERS|TENANT|CONTRACTOR|G\.?C\.?|VENDOR|USER|[A-Z]{2,}\s+CONTRACTOR)\b|"
                 r"\b(?:FURNISHED|SUPPLIED|PROVIDED)\s+(?:AND\s+INSTALLED\s+)?BY\b|\bO\.?F\.?C\.?I\.?\b|\bO\.?F\.?O\.?I\.?\b|"
                 r"\bC\.?F\.?C\.?I\.?\b|\bN\.?I\.?C\.?\b|\bOWNER\s+(?:FURNISHED|SUPPLIED|PROVIDED)\b")
_PROPERTY_VALUE = {**{w: _DIM_VALUE for w in "dimension dimensions dimensioned size sizes sizing depth depths width "
                      "widths height heights length lengths thickness clearance clearances spacing".split()},
                   **{w: _MODEL_VALUE for w in "model models catalog".split()},
                   **{w: _RATING_VALUE for w in "rating ratings".split()},
                   **{w: _LOAD_VALUE for w in "capacity capacities load loads weight weights".split()},
                   **{w: r"\b\d+(?:\.\d+)?\b|\(\d+\)|\bTYP\.? OF \d+" for w in "amount amounts quantity quantities count counts "
                                                                      "total totals tally".split()},
                   **{w: _DETAIL_VALUE for w in "detail details".split()},
                   # who furnishes it: "AP DEVICES BY OWNER", "FURNISHED BY OTHERS", "OFCI"
                   **{w: _SUPPLY_VALUE for w in "supplier suppliers furnisher provider responsibility furnished "
                                                "supplied".split()}}
# what a thing is, never the thing: "no grade is stated" asks which thing's grade
_ATTRIBUTE_WORDS = frozenset("grade grades finish finishes color colors colour colours type types material materials "
                             "style styles manufacturer manufacturers mfr mfg maker makers brand brands rep reps "
                             "representative representatives supplier suppliers vendor vendors number numbers layer layers "
                             "component components profile profiles".split())
# a claim about "it" / "that entry": the thing is what the paragraph named before it
_ANAPHOR = re.compile(r"\b(?:it|them|(?:its|their)(?!\s+own\b)|that\s+(?:entry|row|item|one|line|tag|callout|note)|this\s+(?:entry|row|item|"
                      r"one|line|tag|callout|note)|the\s+(?:entry|row)\s+itself)\b", re.I)
# "in this set", "on this job": the documents or the project, never a thing named before
_PLACE_WORDS = frozenset("set sets drawing drawings sheet sheets plan plans page pages project job building package "
                         "document documents manual record index book specification specifications spec specs "
                         "schedule site contract bid".split())
_NAMED_ITEM = re.compile(r"\b(?:door|room|opening|panel|unit|fixture|window)\s+[A-Z]?\d{1,4}[A-Z]?\b", re.I)
_MARK_TOKEN = re.compile(r"(?<![\w/-])[A-Z]{1,4}-?\d{1,3}[A-Z]?(?![\w/-])")
_TAG_LIKE = re.compile(r"^[A-Z]{1,3}-?\d{1,3}[A-Z]?$")


def _lemma(word: str) -> str:
    w = word.lower().strip("'’,;:")
    if len(w) > 4 and w.endswith(("ies", "ied")):
        return w[:-3] + "y"
    for suf in ("ing", "ed", "es", "s"):
        if w.endswith(suf) and len(w) - len(suf) >= 3 and not w.endswith("ss"):
            base = w[:-len(suf)]
            if suf == "es" and not base.endswith(("ch", "sh", "x", "ss", "z")):
                continue
            return base[:-1] if suf in ("ing", "ed") and len(base) > 3 and base[-1] == base[-2] \
                and base[-1] in "bdgmnprt" else base
    return w


def _wh_clause(raw: str):
    """(noun phrase, predicate lemma) of "what the grid may carry" / "how the grab bars attach" / "whether the heads are
    recessed" / "what size the joists are"; None when ``raw`` is not a wh-clause."""
    m = _WH.match(re.sub(r"\([^()]*\)", " ", re.sub(r"[*_`\"“”]", " ", str(raw or ""))))
    if not m:
        return None
    wh = m.group("wh").lower()
    toks = re.findall(r"[A-Za-z0-9][\w'’/-]*", m.group("rest"))
    prop = []
    if (wh in ("what", "which") or wh.startswith("how ")) and toks and toks[0].lower() in _PROPERTY_VALUE:
        prop.append(toks.pop(0))
    np_toks, pred = [], ""
    if wh in ("what", "who") and len(toks) > 1 and re.fullmatch(r"[a-z]{3,}s", toks[0]) and toks[0] not in _PROPERTY_VALUE:
        # "what drives DCV", "who supplies the APs": the verb first, its object is the thing
        obj = []
        for t in toks[1:]:
            if t.lower() in _NP_END or t.lower() in ("or", "and", "beyond"):
                break
            obj.append(t)
        return " ".join(obj), ""        # the verb is the question's ("what drives"), never a word the set must print
    for i, t in enumerate(toks):
        low = t.lower()
        if low in _AUX:
            nxt = [x for x in toks[i + 1:i + 4] if x.lower() not in ("be", "been", "to", "actually", "safely", "really")]
            pred = nxt[0] if nxt and nxt[0].lower() not in _NP_END else ""
            break
        if np_toks and _lemma(low) in _PREDICATE_FAMILY:
            pred = t
            break
        if low in _NP_END:
            break
        np_toks.append(t)
    return " ".join(np_toks + prop), (_lemma(pred) if pred else "")


def _exclusive_thing(text: str, before: int) -> str:
    """The noun phrase of "the set only tells you Y" just before a claim (same paragraph), or ""."""
    lo = max(0, before - 300)
    chunk = text[lo:before]
    chunk = chunk[chunk.rfind("\n\n") + 1:] if "\n\n" in chunk else chunk
    ms = list(_ONLY_TELLS.finditer(chunk))
    if not ms:
        return ""
    y = ms[-1].group("y") or ms[-1].group("y2") or ""
    y = re.split(r",|;|\band\b|\bbut\b|\bnot\b|\bwith\b|\bfor\b", y, flags=re.I)[0]
    return _np(y)


def _expand(np_: str, y_np: str) -> str:
    """X named by the exclusivity Y: "grid" in "the ceiling grid layout" → "ceiling grid"; "it" → "ceiling grid"."""
    from agent_v2.textsearch import _stem
    yw, xw = y_np.split(), np_.split()
    if not yw:
        return np_
    if not xw or all(w.lower() in _PRONOUN for w in xw):
        while len(yw) > 1 and yw[-1].lower() in _ASPECT:
            yw.pop()
        return " ".join(yw)
    first = _stem(re.sub(r"['’]s$", "", xw[0]))
    for i, w in enumerate(yw):
        if i and _stem(re.sub(r"['’]s$", "", w)) == first:
            pre = [p for p in yw[:i] if p.lower() not in {x.lower() for x in xw}]
            return " ".join(pre + xw)
    return np_


def _content_words(np_: str) -> list[str]:
    from agent_v2.record import subject_terms
    sub = subject_terms(np_, None, None)
    return [w for w in sub["words"] + sub["common"] if w not in _DISCIPLINE_OF and w not in _PROPERTY_VALUE
            and w not in _ATTRIBUTE_WORDS] \
        + list(sub["marks"]) + list(sub["refs"])


def _only_generic(np_: str) -> bool:
    """The subject is a discipline, generic or property word alone ("structural", "information", "dimensions")."""
    if re.search(r"(?<![A-Za-z])[A-Z]{2,5}s?(?![A-Za-z])", np_) and not re.fullmatch(r"\W*[A-Z]{2,5}\W*", np_):
        return False        # "the AP supplier", "DCV control": an abbreviation names the thing
    low = [w.lower().strip(",;:") for w in np_.split()]
    if re.search(_SHEET_TOKEN, np_) or any(w in _SHEETISH for w in low) or any(w in _DOC_NOUNS for w in low):
        return False        # a sheet, a discipline's sheets, a document: judged on the inventory and the file list
    return not _content_words(np_)


# the claim verbs and their inflections ("prints", "listed"): never the noun phrase a claim is about
_VERB_WORDS = frozenset([*(f for b in re.sub(r"\\s\+\(\?:[^)]*\)", "", _BASE).split("|")
                           for f in (b, b + "s", b + "es", b + "ed", b + "d", re.sub(r"y$", "ies", b), re.sub(r"y$", "ied", b))),
                         "marked", "labelled", "labeled", "drawn", "shown", "given", "written", "printed", "noted"])


def _nearest_np(sentence: str, at: int, skip: set) -> str:
    """The noun phrase of the sentence nearest ``at`` (the claim's subject), from its content words, or ""."""
    from agent_v2.record import _GENERIC_WORDS, _SUBJECT_STOP, _DISCIPLINE_TERMS
    bad = (_SUBJECT_STOP | _GENERIC_WORDS | _DISCIPLINE_TERMS | _NP_END | _NP_LEAD | _NOT_A_SUBJECT | _SHEETISH | _FILLER
           | set(_DISCIPLINE_OF) | set(_PROPERTY_VALUE) | _VERB_WORDS)
    runs, cur, last = [], [], -9
    for m in re.finditer(r"[A-Za-z][\w'’-]*", sentence):
        low = m.group(0).lower()
        ok = len(low) >= 3 and low not in bad and low not in skip and not low.endswith("ly") \
            and not re.fullmatch(_SHEET_TOKEN, m.group(0))
        if ok and cur and sentence[last:m.start()].strip(" -") == "":
            cur.append(m)
        elif ok:
            if cur:
                runs.append(cur)
            cur = [m]
        else:
            if cur:
                runs.append(cur)
            cur = []
        last = m.end()
    if cur:
        runs.append(cur)
    if not runs:
        return ""
    best = min(runs, key=lambda r: min(abs(r[0].start() - at), abs(r[-1].end() - at)))
    return " ".join(x.group(0) for x in best[:4])


def _split_properties(sub: dict) -> tuple[dict, list[str]]:
    """(the subject without its property words, the property words). Only when a word or mark of the thing remains."""
    props = [w for w in (sub.get("words") or []) + (sub.get("common") or []) if w in _PROPERTY_VALUE]
    core_words = [w for w in sub.get("words") or [] if w not in _PROPERTY_VALUE]
    if not props or not (sub.get("marks") or sub.get("refs") or core_words):
        return sub, []
    core = {**sub, "words": core_words, "common": [w for w in sub.get("common") or [] if w not in _PROPERTY_VALUE],
            "sequence": [w for w in sub.get("sequence") or [] if w not in _PROPERTY_VALUE],
            "aliases": {k: v for k, v in (sub.get("aliases") or {}).items() if k not in _PROPERTY_VALUE}}
    return core, props


def _part_check(props: list[str], predicate: str, blank: bool, terms, need):
    """A test of the parts a passage must print besides the thing: one property (its word, unless the claim is that the
    field is blank, or a value of its kind near the thing) and the predicate's family. None: nothing besides."""
    from agent_v2 import textsearch
    if not props and not predicate:
        return None
    groups = [(None if blank else textsearch.word_rx(w), re.compile(_PROPERTY_VALUE[w])) for w in props]
    pred_rx = re.compile(_PREDICATE_FAMILY.get(predicate) or textsearch.word_rx(predicate).pattern, re.I) \
        if predicate else None
    near = [t for t in terms if t[1] in need]

    def ok(text: str) -> bool:
        up = " ".join(str(text or "").upper().split())
        if pred_rx and not pred_rx.search(up):
            return False
        if not groups:
            return True
        for word_rx, _v in groups:
            if word_rx is not None and (word_rx.search(up) or word_rx.search(re.sub(r"\s+", "", up))):
                return True
        # a text layer that letter-spaces or glues words ("4 2" G R A B B A R"): judged on the text without spaces
        spaced = [m for _k, _t, pats in near for p in pats for m in p.finditer(up)]
        # a printed note wraps over lines (" / "): a new line ends the clause only where a new note or item starts
        body, spots, cut = (up, spaced, r";| / (?=\(?(?:\d{1,2}|[A-Z]{1,2})[.)]\s)| · ") if spaced else \
            (re.sub(r"\s+", "", up), [m for _k, _t, pats in near for p in pats
                                      for m in p.finditer(re.sub(r"\s+", "", up))], r";|·")
        for _w, value_rx in groups:
            for v in value_rx.finditer(body):
                if _TAG_LIKE.match(v.group(0)) or re.fullmatch(_SHEET_TOKEN, v.group(0)):
                    continue
                # the thing's own value: just before it ("2X10 JOISTS") or after it in the same clause or line
                if any((s.start() - 20 <= v.start() < s.start() and not re.search(cut, body[v.end():s.start()]))
                       or (s.end() <= v.start() <= s.end() + 160 and not re.search(cut, body[s.end():v.start()]))
                       for s in spots):
                    return True
        return False
    return ok


def _np(text: str) -> str:
    """The claimed-absent noun phrase: markdown, determiners and fillers dropped, cut at the first verb, preposition of
    place or conjunction of a new clause, at most eight words."""
    t = re.sub(r"[*_`\"“”‘’]", " ", str(text or ""))
    t = re.sub(r"\([^)]*\)", " ", t)
    # "spacing of its own", "a note by itself": the reflexive tail says nothing about the thing
    t = re.sub(r"\s+(?:of|on|in)\s+(?:its|their|his|her|our|my|your)\s+own\b.*$|\s+by\s+(?:it|them)sel(?:f|ves)\b.*$",
               " ", t, flags=re.I)
    out = []
    for w in t.split():
        low = w.lower().strip(",;:")
        if low in _NP_END or low.endswith("n't"):
            break
        out.append(w.strip(",;:"))
        if len(out) >= 8:
            break
    while out and out[0].lower() in _NP_LEAD:
        out.pop(0)
    while out and out[-1].lower() in _NP_TAIL:
        out.pop()
    return " ".join(out).strip(" -–—")


def _scope_of(doc: str) -> str:
    """What a claim is about: the whole set, one sheet, the schedules, the specifications, the notes, the drawings or one
    discipline's sheets."""
    d = (doc or "").lower()
    m = re.search(_SHEET_TOKEN, doc or "")
    if m:
        return "sheet:" + m.group(0)
    if re.search(r"\bschedules?\b", d):
        return "schedule"
    if re.search(r"\bspec|project\s+manual|\bmanual\b|\bsections?\b|\bbook\b", d):
        return "spec"
    if re.search(r"\bnotes\b|\blegends?\b", d):
        return "note"
    for word, disc in _DISCIPLINE_OF.items():
        if re.search(r"\b" + word + r"\b", d) and re.search(r"\b(?:sheets?|drawings?|plans?|set|pages?)\b", d):
            return "discipline:" + disc
    if re.search(r"\b(?:drawings?|plans?|sheets?|pages?)\b", d):
        return "drawings"
    return "all"


_TRADE_TERMS = {"fire alarm": "fire_protection", "fire protection": "fire_protection", "sprinkler": "fire_protection",
                "plumbing": "plumbing", "electrical": "electrical", "electric": "electrical", "mechanical": "mechanical",
                "hvac": "mechanical", "structural": "structural", "civil": "civil", "landscape": "landscape",
                "architectural": "architectural", "telecom": "telecommunications", "low voltage": "telecommunications"}


def _sheet_need(need: list[str], passage: dict, disc_of) -> list[str]:
    """The required terms a passage must print itself: a trade word the passage's own sheet carries is satisfied by the
    sheet ("fire alarm notice period" in a note on FA-001 that says PRIOR NOTIFICATION … DAYS IN ADVANCE)."""
    disc = disc_of(passage.get("sheet") or "") if passage.get("sheet") else ""
    kept = [t for t in need if not (disc and _TRADE_TERMS.get(t) == disc)]
    return kept or need


def _term_list(text: str) -> bool:
    """An abbreviation or symbol list column ("MEDIUM / MEMBRANE / MEZZANINE / MANUFACTURER"): terms defined, not a
    passage that uses them."""
    parts = [x.strip() for x in re.split(r"\s+/\s+|\s+·\s+", str(text or "")) if x.strip()]
    return len(parts) >= 4 and all(len(x.split()) <= 3 and not re.search(r"\d", x) for x in parts)


def _shared_modifier(members: list[str]) -> list[str]:
    """"a trim material, profile or size": the first member's leading words modify every one-word member after it
    ("trim profile", "trim size")."""
    if len(members) < 2:
        return members
    head = re.sub(r"^(?:(?:a|an|the|any|no)\s+)", "", members[0].strip(), flags=re.I).split()
    if len(head) < 2:
        return members
    mod = " ".join(head[:-1])
    return [members[0], *[f"{mod} {m.strip()}" if len(m.split()) == 1 else m for m in members[1:]]]


def _doc_list(first: str, rest: str) -> list[str]:
    """"…gives a deck-cutting, curb or angle-frame detail at a roof-deck duct opening": the coordinated members, each
    with the list's head noun and qualifier ("curb detail at a roof-deck duct opening"); [] when ``rest`` lists none."""
    if _WH.match(re.sub(r"[*_`\"“”]", " ", first)):
        return []           # "what drives DCV (CO2 or occupancy sensing)": a wh-clause, its own subject
    first = re.sub(r"\([^)]*\)", " ", first)
    rest = re.sub(r"\([^)]*\)", " ", rest)
    lm = re.match(r"((?:\s*,\s*[^,.;:!?\n]{2,60}?)*\s*,?\s+(?:or|and|nor)\s+[^,.;:!?\n]{2,120})", rest)
    pair = re.match(r"^(?P<a>[^,]{2,40}?)\s+(?:or|nor)\s+(?P<b>.{2,120})$", first.strip())
    if not lm and pair and not re.search(r"\b(?:is|are|was|were|has|have)\b", first):
        # "a curb or angle-frame detail at a roof-deck opening": the list inside the subject itself
        return _doc_list(pair.group("a"), " or " + pair.group("b"))
    if not lm or len(first.split()) > 4 or re.search(r"\b(?:is|are|was|were|has|have|had|will|can|could|may|must|"
                                                       r"should|does|do|did|remains?|stays?)\b", lm.group(1), re.I):
        return []           # ", and the projector's power is open": a new clause, not a member of the list
    chunks = [first, *[c for c in re.split(r"\s*,\s*", lm.group(1).strip(" ,")) if c.strip()]]
    chunks = [*chunks[:-1], *re.split(r"\s+(?:or|and|nor)\s+", chunks[-1])]
    chunks = [re.sub(r"^\s*(?:(?:or|and|nor)\s+)+", "", c).strip() for c in chunks if c.strip()]
    tail = chunks[-1]
    qm = re.search(r"\s+(?:at|for|of|on|in|to|from|with|under|over|between)\s+.+$", tail)
    qual = qm.group(0) if qm else ""
    core = tail[:qm.start()] if qm else tail
    head = core.split()[-1] if core.split() and len(core.split()) > 1 else ""
    # the qualifier's noun phrase is part of each member's thing (_np cuts at the preposition)
    qnp = re.sub(r"^\s*(?:at|for|of|on|in|to|from|with|under|over|between)\s+(?:(?:a|an|the|each|every|any)\s+)?", "",
                 qual).strip()
    out = []
    for c in [*chunks[:-1], core]:
        # a one-word modifier ("curb") takes the list's head ("curb detail"); a full noun phrase stays itself
        bare = re.sub(r"^(?:(?:a|an|the|any|each|every|no)\s+)", "", c.strip(), flags=re.I)
        x = c if not head or head.lower() in c.lower() or len(bare.split()) > 1 else f"{c} {head}"
        # joined by "of" (_np keeps it; _subject reads what follows it as which one, not words the passage must print)
        out.append(f"{x} of {qnp}".strip() if qnp else x)
    return _shared_modifier(out)


def absence_claims(reply: str) -> list[dict]:
    """Absence and "only X" claims in ``reply``: [{kind, sentence, span (of the sentence), claim_span, subject, verb,
    scope, place, value?, predicate? (of a wh-clause: "carry"), blank? (a field left blank / TBD)}] in reply order. Quoted passages, chips and links are not claims (``_prose``)."""
    text = re.sub(r"\*\*|__", "  ", _prose(reply))      # "does **not** give": emphasis blanked, offsets kept
    # "the anchor itself — type, size, embedment, spacing — is not printed": an aside between dashes is blanked
    text = re.sub(r"\s[—–]\s[^—–\n.]{1,80}?\s[—–](?=\s)", lambda m: " " * len(m.group(0)), text)
    out, seen = [], set()

    def add(kind, sent_span, claim_span, subj, verb="", scope="all", place="", value="", blank=False, member=False):
        predicate = ""
        # the claim's own clause (a dash, semicolon or colon starts a new statement)
        lead_in = re.split(r"\s[—–-]\s|—|[;:()]", text[sent_span[0]:claim_span[0]])[-1]
        if re.search(r"\bwhether\b|\b(?:if|unless|in\s+case)\s+(?!not\b)[^,;:]{0,80}$", lead_in, re.I):
            return False            # "whether it's a flush face with no glazing cut or a framed lite": asked, not said
        back = re.search(r"\s+(?:for|of|on|at|in)\s+(?:this|that|these|those|the\s+same)\s+(?P<w>[a-z]+)\s*$", str(subj or ""), re.I)
        if back and kind != "only" and back.group("w").lower() not in _PLACE_WORDS:
            # "the hinges for this door": the door the reply named before (door 101A); none named, not checkable
            before = text[max(0, sent_span[0] - 600):sent_span[0]]
            prior = sorted([(t.start(), t.group(0)) for t in _NAMED_ITEM.finditer(before)
                            if t.group(0).split()[0].lower() == back.group("w").lower()]
                           + [(t.start(), t.group(0)) for t in _MARK_TOKEN.finditer(before)
                              if not re.fullmatch(_SHEET_TOKEN, t.group(0))])
            if not prior:
                return False
            subj = subj[:back.start()] + " for " + prior[-1][1]
        quoted = None
        if re.match(r"\s*(?:the\s+|a\s+|any\s+)?(?:words?|terms?|phrases?|wording|label)\s{2,}", str(subj or "") + "  ", re.I):
            # quotes are blanked in the prose: the quoted term is read from the reply itself
            quoted = re.search(r"\b(?:words?|terms?|phrases?|wording|label)\s+[\"“‘']([^\"”’'\n]{2,60})[\"”’']",
                               reply[claim_span[0]:sent_span[1]], re.I)
            if not quoted:
                return False
        if quoted:
            subj = quoted.group(1)          # 'never prints the word "boring"': the quoted term is the subject
        else:
            subj = re.sub(r"^\s*(?:a\s+|any\s+|the\s+)?(?:single\s+)?words?\s+(?:on|about|of|regarding)\s+", "",
                          str(subj or ""), flags=re.I)
        if kind != "only":
            wh = _wh_clause(subj)
            if wh is not None:
                subj, predicate = wh
        np_ = _np(subj)
        if kind != "only":
            y = _exclusive_thing(text, claim_span[0])
            if y:
                np_ = _expand(np_, y)
            elif not np_ or all(w.lower() in _PRONOUN for w in np_.split()):
                return False            # "nothing says what it may carry" with nothing naming "it": not checkable
        if not place and kind != "only":
            # "I couldn't find an exit sign in the electrical sheets": the place after the noun phrase
            raw = re.sub(r"[*_`]", " ", str(subj or ""))
            pm = re.search(_PLACE, raw[raw.lower().find(np_.split()[-1].lower()) + len(np_.split()[-1]):] if np_ else "",
                           re.I)
            if pm:
                place = pm.group(0)
                scope = _scope_of(place) if scope == "all" else scope
        if kind != "only":
            w = _WRAPPER.match(np_)
            if w:
                wrapper = w.group("w").lower()
                np_ = _np(w.group("rest"))
                scope = ("schedule" if wrapper.startswith("sched") else "spec" if wrapper.startswith(("spec", "section"))
                         else "note" if wrapper.startswith("note") else scope)
                if wrapper.startswith(("reference", "mention")):
                    verb = "referenced"
            elif re.search(r"\bschedules?$", np_, re.I) and scope == "all":
                scope = "schedule"
        if not (re.search(r"[A-Za-z]{3}", np_) or re.search(_SHEET_TOKEN, np_)) or np_.split()[0].lower() in _NOT_A_SUBJECT:
            return False
        if kind != "only" and _only_generic(np_):
            # "no structural information is given for the canopy": never searched on "structural" alone; the noun
            # phrase nearest the claim names the thing (with the claim's property words), else the claim is skipped
            s0, s1 = sent_span
            sent = text[s0:s1]
            words = {w.lower() for w in np_.split()}
            at = sent.lower().find(np_.split()[0].lower()) if np_ else claim_span[0] - s0
            pre = sent[:max(0, claim_span[0] - s0)].rstrip()
            props = [w for w in np_.split() if w.lower() in _PROPERTY_VALUE or w.lower() in _ATTRIBUTE_WORDS]
            if _ANAPHOR.search(sent[max(0, claim_span[0] - s0):]) or re.match(r"\s*(?:that|this|the)\s+(?:entry|row|item|line)\b",
                                                                             sent, re.I):
                # "no manufacturer is printed with it": the thing is the last mark the paragraph named (W1), never
                # whatever product the set prints a manufacturer for; no mark named, no checkable claim
                para = text[max(0, s0 - 600):s0]      # this paragraph and the one before it
                marks = [m.group(0) for m in _MARK_TOKEN.finditer(_prose(para)) if not re.fullmatch(_SHEET_TOKEN, m.group(0))]
                if not marks:
                    return False
                near = marks[-1]
            else:
                near = _nearest_np(pre, len(pre), words) if pre else ""
                if not (near and pre.lower().endswith(near.split()[-1].lower())):
                    near = _nearest_np(sent, max(0, at), words)     # "the J-hook detail prints no spacing": J-hook first
                if not near:
                    # "No grade is stated anywhere. Nothing … names an AWI grade for the casework.": the next sentence
                    # of the paragraph says what the attribute belongs to (its last noun phrase)
                    nxt = re.match(r"\s*([^\n]*?[.!?])(?=\s|$)", text[s1:s1 + 400])
                    near = _nearest_np(nxt.group(1), len(nxt.group(1)), words) if nxt else ""
            if not near:
                return False
            np_ = " ".join([near, *props])
        key = (np_.lower(), scope, value.lower())
        if key in seen:
            return False
        seen.add(key)
        s0, s1 = sent_span
        out.append({"kind": kind, "sentence": " ".join(reply[s0:s1].split()), "span": sent_span, "claim_span": claim_span,
                    "subject": np_, "verb": " ".join(str(verb or "").lower().split()), "scope": scope, "place": place,
                    **({"value": value} if value else {}), **({"predicate": predicate} if predicate else {}),
                    **({"blank": True} if blank else {}), **({"member": True} if member else {})})
        return True

    pos = 0
    for line in text.splitlines(keepends=True):
        lo, body = pos, line.rstrip("\n")
        pos += len(line)
        s = body.strip()
        if not s or (s.startswith("|") and s.count("|") >= 2):
            continue                    # tables: below
        m = _LABEL.match(body)
        if m:
            add("label", (lo, lo + len(body)), (lo + m.start(), lo + m.end()), m.group("subj"), m.group("verb"))
            continue
        for sm in re.finditer(r"(?:[^.!?]|[.!?](?![*_)\"”’]*(?:\s|$)))+(?:[.!?]+[*_)\"”’]*(?=\s|$)|$)", body):
            sent = sm.group(0)
            if not sent.strip() or sent.rstrip().endswith("?"):
                continue
            s0, s1 = lo + sm.start(), lo + sm.end()
            taken = []
            for om in _ONLY.finditer(sent):
                add("only", (s0, s1), (s0 + om.start(), s0 + om.end()), om.group("subj"), "only",
                    place=om.group("place") or "", value=_np(om.group("val")) or om.group("val").strip())
                taken.append(om.span())
            for om in _ONLY_MARK.finditer(sent):
                add("only", (s0, s1), (s0 + om.start(), s0 + om.end()), om.group("val"), "only", value=om.group("val"))
                taken.append(om.span())
            for kind, rx in _ABS_PATTERNS:
                for m in rx.finditer(sent):
                    if any(a <= m.start() < b or a < m.end() <= b for a, b in taken):
                        continue
                    if kind in ("after", "blank"):
                        full = m.group("pre")
                        pre = re.split(r",|;|—|–|\s-\s|\bbut\b|\bhowever\b|\balthough\b|\bthough\b|\bwhile\b|\bbecause\b|"
                                       r"\bsince\b|\bso\b|\band\s+(?=the\b|a\b|an\b|no\b|it\b)", full, flags=re.I)[-1]
                        pre = " ".join(pre.split()[-7:])
                        g = m.groupdict()
                        verb = g.get("verb") or g.get("verb2") or g.get("verb3") or ""
                        place = verb if re.match(_PLACE, verb, re.I) else ""
                        pm = re.match(r"\s*(?:anywhere\s+)?(" + _PLACE + ")", sent[m.end():m.end() + 80], re.I)
                        if pm:
                            place = place or pm.group(1)
                        if kind == "after" and (g.get("verb3") or g.get("verb2") == "nowhere") and not place \
                                and not re.search(_PLACE_NOUN, sent, re.I):
                            continue        # "doesn't appear" with nothing about the documents: not a claim on them
                        start = s0 + m.start() + full.rfind(pre.split()[0]) if pre else s0 + m.start()
                        add("absence", (s0, s1), (start, s0 + m.end()), pre, verb, _scope_of(place), place,
                            blank=kind == "blank")
                        lm = re.search(r"(?:^|—|–|:|\bso\b|\bthe\b)\s*(?P<list>[^—–:;]*?,[^—–:;]*?\b(?:and|or)\s+[^—–:;,]+)$",
                                       full.strip(), re.I)
                        if lm and kind == "after":
                            tail = re.split(r"\s+(?:and|or)\s+", lm.group("list"))[-1]
                            # the last member's qualifier is every member's ("…hinges and weatherstrip for this door")
                            qm = re.search(r"\s+(?:for|of|on|at|in)\s+(?P<q>.+)$", tail)
                            qual = qm.group(0) if qm else ""
                            chunks = re.split(r"\s*,\s*", lm.group("list"))
                            members = [*chunks[:-1], *re.split(r"\s+(?:and|or)\s+", chunks[-1])]
                            for x in members:
                                x = re.sub(r"^\s*(?:(?:and|or|so|then|thus|hence)\s+)+", "", x)
                                x = x if not qual or x.endswith(qual.strip()) else x + qual
                                if x.strip() and x.strip() != pre.strip():
                                    add("absence", (s0, s1), (start, s0 + m.end()), x, verb, _scope_of(place), place)
                    elif kind == "no":
                        np_ = _np(m.group("subj"))
                        if not np_:
                            continue
                        after = sent[m.start("subj") + len(m.group("subj").split(np_.split()[-1], 1)[0])
                                     + len(np_.split()[-1]):][:90]
                        before = sent[:m.start()]
                        # "No start/stop hours, day-of-week limits or noise limits are printed in the set": the
                        # coordinated list between the first noun phrase and the claim's verb; each member is a claim
                        members = []
                        lm = _NO_LIST.match(after)
                        if lm:
                            members = [x for x in re.split(r"\s*,\s*(?:(?:or|and|nor)\s+)?|\s+(?:or|and|nor)\s+",
                                                           lm.group("list")) if x.strip()]
                            after = after[lm.end("list"):]
                        place_m = re.match(r"\s*(?:\w+\s+){0,3}?(?:anywhere\s+)?(" + _PLACE + ")", after, re.I)
                        verb_m = re.match(r"\s*(?:is|are|was|were|has\s+been|have\s+been|appears?|seems?)?\s*(?:\w+ly\s+)?"
                                          r"(?:been\s+)?(" + _PART + r"|prints?|appears?|shows?\s+up|exists?)\b", after, re.I)
                        exist_m = re.search(r"\bthere\s+(?:is|are|was|were)\s+$|\bthere's\s+$", before, re.I)
                        if not (place_m or verb_m or (exist_m and re.search(_PLACE, after, re.I))
                                or (exist_m and _WRAPPER.match(np_))):
                            continue        # "no change", "no conflict": nothing said about the documents
                        place = place_m.group(1) if place_m else (re.search(_PLACE, after, re.I) or [""])[0] \
                            if exist_m else ""
                        verb = verb_m.group(1) if verb_m else "in the set"
                        pair = [x for x in re.split(r"\s+(?:or|nor)\s+", np_) if _content_words(x)]
                        if not members and len(pair) > 1:
                            members = pair          # "no start/stop hours or day-of-week limits are printed"
                        else:
                            add("absence", (s0, s1), (s0 + m.start(), s0 + m.end()), m.group("subj"), verb,
                                _scope_of(place), place)
                        for x in members:
                            add("absence", (s0, s1), (s0 + m.start(), s0 + m.end()), x, verb, _scope_of(place), place,
                                member=True)
                    elif kind == "cleft":
                        if not (re.match(r"none|nothing", m.group("doc"), re.I) or m.group("verb")):
                            continue        # "what the schedule lists: …" (no negation): not a claim
                        verb = m.group("verb") or m.group("verb2") or ""
                        body = m.group("subj")
                        first, _, rest = body.partition(",")
                        members = _doc_list(first, ("," + rest) if rest else "") or _shared_modifier(
                            [x for x in re.split(r"\s*,\s*|\s+(?:and|or|nor)\s+", body) if x.strip()])
                        got = False
                        for x in members[:6]:
                            got = add("absence", (s0, s1), (s0 + m.start(), s0 + m.end()), x, verb,
                                      _scope_of(m.group("doc")), m.group("doc"), member=len(members) > 1) or got
                        if not got:
                            continue
                    elif kind == "mark":
                        if re.fullmatch(_SHEET_TOKEN, m.group("mark")):
                            continue        # "A-501 has no X" is a sheet claim, read by the document forms
                        if not add("absence", (s0, s1), (s0 + m.start(), s0 + m.end()),
                                   f"{m.group('mark')} {m.group('subj')}", "has no", "all", ""):
                            continue
                    else:
                        doc = m.groupdict().get("doc") or ""
                        verb = m.groupdict().get("verb") or "in the set"
                        subj = m.group("subj")
                        members = _doc_list(subj, sent[m.end():]) if kind == "doc" else []
                        got = False
                        for x in members or [subj]:
                            got = add("absence", (s0, s1), (s0 + m.start(), s0 + m.end()), x, verb,
                                      _scope_of(doc) if kind == "doc" else "all", doc, member=len(members) > 1) or got
                        if not got:
                            continue        # "no schedule defines it": nothing checkable; the sentence's other claims stand
                    taken.append(m.span())
    for cell in _table_cells(text):
        add("label", cell["span"], cell["span"], cell["subject"], "not specified")
    out.sort(key=lambda c: c["span"][0])
    return out


def _table_cells(text: str) -> list[dict]:
    """Markdown table cells that state absence ("not specified", "none shown"), with the row's first cell and the
    column header as the subject."""
    out, head, pos = [], None, 0
    for line in text.splitlines(keepends=True):
        lo = pos
        pos += len(line)
        s = line.strip()
        if not (s.startswith("|") and s.count("|") >= 2):
            head = None
            continue
        cells = s.strip("|").split("|")
        if head is None:
            head = [c.strip() for c in cells]
            continue
        if all(re.fullmatch(r"\s*:?-{2,}:?\s*", c) for c in cells if c.strip()):
            continue
        off = lo + line.index("|") + 1
        for i, c in enumerate(cells):
            if i and _CELL_ABSENT.match(c.strip()) and cells[0].strip():
                col = re.sub(r"[*_`]", "", head[i]).strip() if i < len(head) else ""
                subj = f"{re.sub(r'[*_`]', '', cells[0]).strip()} {col}".strip()
                out.append({"span": (off, off + len(c)), "subject": subj})
            off += len(c) + 1
    return out


def _subject(np_: str, project_id: str | None) -> dict:
    """The claim's subject as the full-text search takes it (agent_v2.record.subject_terms), with the discipline word
    kept as a required word and the trade spellings of property words (MFR for manufacturer)."""
    from agent_v2.record import subject_terms
    # "working-space" is printed WORKING SPACE (the glued spelling below still matches WORKINGSPACE)
    sub = subject_terms(re.sub(r"(?<=[A-Za-z]{2})-(?=[A-Za-z]{2})", " ", np_), None, project_id)
    low = np_.lower()
    for word in _DISCIPLINE_OF:
        if re.search(r"\b" + word + r"\b", low) and word not in sub["words"] + sub["common"]:
            sub["words"].append(word)
    for part in re.findall(r"[A-Za-z]{3,}(?=-[A-Za-z])|(?<=[A-Za-z]-)[A-Za-z]{3,}", np_):
        # "series-rated": a compound is specific, its words are required ("series" alone would be a sheet word)
        w = part.lower()
        if w in _NP_LEAD or w in ("specific", "only", "related", "based", "style", "type", "wide", "level"):
            continue        # "fire-alarm-specific": the qualifier is no word the set must print
        if w in sub.get("common", []):
            sub["common"].remove(w)
        if w not in sub["words"] and not any(w in x.split() for x in sub["words"]):
            sub["words"].append(w)
    for acr in re.findall(r"(?<![A-Za-z0-9])([A-Z]{2,5})s?(?![A-Za-z0-9])", np_):
        # "the AP supplier": the abbreviation is the thing, never dropped as a short word
        if acr.lower() not in sub["words"] and acr not in sub.get("marks", []):
            sub["words"].append(acr.lower())
    for w in re.findall(r"[a-z]+", np_.lower()):
        # "count of penetrations": the property asked is kept (the search drops it as a common word), so a passage must
        # print a value of it ("(4)", "TYP OF 8"), not merely the thing
        if w in _PROPERTY_VALUE and w not in sub["words"] + sub["common"]:
            sub["common"].append(w)
    _PREP = r"\s+(?:of|for|from|at|on|in|to|under|near|around|behind|below|above|along|through|between)\s+"
    head, tail = re.split(_PREP, np_, maxsplit=1)[0], ""
    if re.search(_PREP, np_):
        tail = re.split(_PREP, np_, maxsplit=1)[1].lower()
    head_terms = [w for w in sub["words"] if w in head.lower() and w not in _PROPERTY_VALUE]
    if tail and head_terms:
        # "the bottom plate of an interior non-bearing wall", "a sleeve size from a footing for a plumbing penetration":
        # the thing is the subject; the phrase after it says which one, so the detail that draws the thing ("2x PT SILL
        # PLATE … INTERIOR WALL", "PIPE SLEEVES TO BE 1\" CLEAR") need not repeat every word of it
        for w in list(sub["words"]):
            if w not in head_terms and re.search(r"\b" + re.escape(w), tail) and not re.search(r"\b" + re.escape(w), head.lower()):
                sub["words"].remove(w)
                sub["common"].append(w)
    aliases = dict(sub.get("aliases") or {})
    for w in sub["words"] + sub["common"]:
        if w in _PROPERTY_ALIASES:
            aliases[w] = tuple(dict.fromkeys([*aliases.get(w, ()), *_PROPERTY_ALIASES[w]]))
    # a text layer that drops spaces prints "42"GRABBAR", "FIREEXTINGUISHERCABINET": the phrase glued is a spelling of
    # each of its words (short words are otherwise matched only whole)
    seq = [w for w in dict.fromkeys(sub.get("sequence") or []) if w in sub["words"] + sub["common"]]
    # the thing's own phrase too ("GRABBAR" for "grab bar sizes"): its property words are optional (_split_properties)
    thing = [w for w in seq if w not in _PROPERTY_VALUE]
    for run in ([seq, thing] if thing != seq else [seq]):
        if not 2 <= len(run) <= 4:
            continue
        bases = [re.sub(r"[^A-Z0-9]", "", w.upper()) for w in run]
        bases[-1] = bases[-1][:-1] if len(bases[-1]) > 3 and bases[-1].endswith("S") and not bases[-1].endswith("SS") \
            else bases[-1]
        glued = "".join(bases)
        if len(glued) >= 6:
            for w in run:
                aliases[w] = tuple(dict.fromkeys([*aliases.get(w, ()), glued]))
    sub["aliases"] = aliases
    return sub


def _required(sub: dict) -> list[str]:
    need = list(sub.get("marks") or []) + list(sub.get("refs") or []) + list(sub.get("words") or [])
    if need and all(len(re.sub(r"[^A-Za-z0-9]", "", t)) <= 2 for t in need):
        # "type F elevation": a letter alone is printed everywhere; the thing it marks is required with it
        rest = [w for w in [*(sub.get("common") or []), *_content(sub.get("text") or "")]
                if w.lower() not in _PROPERTY_VALUE and w.lower() not in ("type", "types", "mark", "marks", "tag") and len(w) > 2]
        need += [w for w in dict.fromkeys(rest) if w not in need]
    return need or list(sub.get("common") or [])


def _prints(text: str, terms, need: list[str], negated_ok: bool = False) -> bool:
    """``text`` prints every required term, and none of them only under a negation ("NO DISHWASHER") — unless the claim
    is that nothing mentions it (``negated_ok``: "SERIES RATING IS NOT ACCEPTABLE" mentions series ratings)."""
    from agent_v2 import textsearch
    got = {t for _k, t in textsearch._hits(text, terms)}
    if not need or not set(need) <= got:
        return False
    for _k, t, pats in terms if not negated_ok else ():
        if t not in need:
            continue
        spots = [m for p in pats for m in p.finditer(text)]
        if spots and all(_NEG_BEFORE.search(text[max(0, m.start() - 30):m.start()])
                         or _NEG_AFTER.match(text[m.end():m.end() + 40])
                         or _NEG_AFTER_GLUED.match(text[m.end():m.end() + 30]) for m in spots):
            return False
        # glued text (no spaces in the text layer): "AUTOMATICSPRINKLERSYSTEMNOTREQUIRED"
        compact = re.sub(r"\s+", "", text)
        glued = [m for p in pats for m in p.finditer(compact)]
        if not spots and glued and all(_NEG_AFTER_GLUED.match(compact[m.end():m.end() + 30]) for m in glued):
            return False
    return True


def _in_scope(p: dict, scope: str, place_sheets: set, disc_of) -> bool:
    from project_record.schema import canonical
    kind = p.get("kind") or ""
    if place_sheets and canonical(p.get("sheet") or "") not in place_sheets:
        return False
    if scope == "schedule":
        return kind == "schedule row" or "SCHEDULE" in f"{p.get('text')} {p.get('title')}".upper()
    if scope == "spec":
        return kind.startswith("specification")
    if scope == "note":
        return kind in ("note", "sheet text", "tool result")
    if scope == "drawings":
        return kind != "specification book"
    if scope.startswith("discipline:"):
        return disc_of(p.get("sheet") or "") == scope.split(":", 1)[1]
    return True


# fields of a tool result that hold the documents' own words
_DOC_FIELDS = frozenset({"text", "quote", "value", "description", "title", "heading", "label", "excerpt", "line",
                         "passage", "content", "body", "row_text", "cell", "printed", "callout", "statement", "clause",
                         "requirement", "name", "verbatim"})


def _result_passages(results, terms, need, ok=None) -> list[dict]:
    """Strings of this turn's tool results that print the subject (echoes of the question and the search's own words
    are not evidence), with the sheet of the object that holds them."""
    from agent_v2.record import _ECHO_KEYS
    out, seen = [], set()

    def walk(x, sheet="", depth=0, parent=""):
        if depth > 9 or len(out) >= 12:
            return
        if isinstance(x, dict):
            here = str(x.get("sheet") or x.get("sheet_no") or x.get("sheet_number") or sheet or "")
            for k, v in x.items():
                if k in _ECHO_KEYS or str(k).startswith("_"):
                    continue
                if isinstance(v, str):
                    # the document's own text only (a tool's note to the model — "the sheet is open on the person's
                    # canvas" — is never what the set prints)
                    if not (k in _DOC_FIELDS or parent in ("cells", "lines", "row", "columns")):
                        continue
                    if len(v) >= 4 and v not in seen and _prints(v, terms, need) and (ok is None or ok(v)):
                        seen.add(v)
                        out.append({"kind": "tool result", "sheet": here, "sheet_id": str(x.get("sheet_id") or ""),
                                    "text": v, "field": k})
                else:
                    walk(v, here, depth + 1, k)
        elif isinstance(x, (list, tuple)):
            for v in x:
                if isinstance(v, str) and parent in ("lines", "text", "quotes", "passages") and len(v) >= 4 \
                        and v not in seen and _prints(v, terms, need) and (ok is None or ok(v)):
                    seen.add(v)
                    out.append({"kind": "tool result", "sheet": sheet, "sheet_id": "", "text": v, "field": parent})
                else:
                    walk(v, sheet, depth + 1, parent)
    for r in results or ():
        walk(_json(r))
    return out


def _lead(text: str) -> str:
    """A passage as a reply quotes it: the note's own number ("2.", "DD.") and the cut mark dropped."""
    return re.sub(r"^[…\s]*(?:[A-Z]{1,2}|\d{1,3})[.)]\s*", "", " ".join(str(text).split()))


def _attributed(reply: str, claim: dict, passages: list, terms, need) -> list:
    """The passages the reply, outside the claim itself, does not already give with their sheet (e.g. "the door
    schedule lists no threshold; detail 5/A-501 calls out the threshold as Schluter RENO-T" gives A-501's). Each
    passage is judged on its own: citing A101A's night-work line leaves M001A's note on operating hours unanswered."""
    from project_record.schema import canonical
    a, b = claim["claim_span"]
    rest = _prose(reply[:a] + " " * (b - a) + reply[b:])
    flat = " ".join(reply.split()).upper()
    given = set()
    for sent in re.split(r"(?<=[.!?;])\s+|\n+", rest):
        if sent.strip() and _prints(sent, terms, need):
            given |= {canonical(t) for t in re.findall(_SHEET_TOKEN, sent)}
    return [p for p in passages
            if not (len(p.get("text") or "") > 20 and _lead(p["text"])[:40].upper() in flat)
            and not (p.get("sheet") and canonical(p.get("sheet") or "") in given)]


def _sheet_inventory(rec: dict, sheet_nos=()) -> tuple[dict, dict]:
    """({canonical number: {number, title, sheet_id}} of the uploaded sheets, {canonical number: entry} of the drawing
    index)."""
    from project_record.schema import canonical
    uploaded = {}
    for k, e in ((rec or {}).get("entities") or {}).items():
        if e.get("kind") != "sheet":
            continue
        f = e.get("facts") or {}
        num = f.get("number") or (f.get("number_from_index") or {}).get("number")
        if num:
            uploaded[canonical(num)] = {"number": num, "title": str(f.get("title") or "")[:120], "sheet_id": k[6:]}
    for n in sheet_nos or ():
        uploaded.setdefault(canonical(n), {"number": n, "title": "", "sheet_id": ""})
    idx = ((((rec or {}).get("parts") or {}).get("plans") or {}).get("inventory") or {}).get("index") or {}
    listed = {canonical(x.get("number")): x for x in idx.get("entries") or [] if isinstance(x, dict) and x.get("number")}
    return uploaded, listed


def _check_sheet_claim(claim: dict, rec: dict, sheet_nos) -> dict | None:
    """A claim whose subject is a sheet ("A-501 isn't in the uploaded set", "the index doesn't list A-501") or a
    discipline's sheets ("no electrical drawings were uploaded"), judged against the sheet inventory. None: not one."""
    from project_record.schema import canonical
    np_ = claim["subject"]
    toks = re.findall(_SHEET_TOKEN, np_)
    rest = [w for w in re.findall(r"[A-Za-z]+", re.sub(_SHEET_TOKEN, " ", np_)) if w.lower() not in _SHEETISH | _NP_LEAD]
    uploaded, listed = _sheet_inventory(rec, sheet_nos)
    about_index = bool(_INDEX_WORDS.search(f"{claim.get('place')} {claim['sentence']}")) \
        and not re.search(r"upload|attach|in\s+the\s+(?:uploaded\s+)?(?:set|files|package)", claim["sentence"], re.I)
    if toks and not rest:
        hits = []
        for t in toks:
            k = canonical(t)
            if about_index and k in listed:
                x = listed[k]
                hits.append({"kind": "drawing index entry", "sheet": x.get("listed_on") or "",
                             "text": f"{x.get('number')} {x.get('title') or ''}".strip()})
            elif not about_index and k in uploaded:
                u = uploaded[k]
                hits.append({"kind": "sheet in the uploaded set", "sheet": u["number"], "sheet_id": u["sheet_id"],
                             "text": f"{u['number']} {u['title']}".strip()})
        why = ("the sheet is in the uploaded set" if hits and not about_index else "the drawing index lists it" if hits
               else "listed in the drawing index, not uploaded" if any(canonical(t) in listed for t in toks)
               else "not among the uploaded sheets")
        return {"passages": hits, "why": why}
    words = [w.lower() for w in rest]
    discs = {_DISCIPLINE_OF[w] for w in words if w in _DISCIPLINE_OF}
    if discs and len(words) <= 2 and any(w in _SHEETISH for w in np_.lower().split()):
        from agent_v2.record import _prefix_discipline
        hits = [{"kind": "sheet in the uploaded set", "sheet": u["number"], "sheet_id": u["sheet_id"],
                 "text": f"{u['number']} {u['title']}".strip()}
                for u in uploaded.values() if _prefix_discipline(u["number"]) in discs][:ABSENCE_PASSAGES]
        return {"passages": hits, "why": "the set has sheets of that discipline" if hits else "no sheet of that discipline"}
    return None


def _is_document(np_: str) -> bool:
    words = [w.lower() for w in re.findall(r"[A-Za-z]+", np_)]
    return bool(words) and any(w in _DOC_NOUNS for w in words[-2:])


def _check_document_claim(claim: dict, project_dir, rec: dict, sub: dict) -> dict | None:
    """"The geotechnical report isn't uploaded": judged against the project's own files and sheet titles, never against
    passages that refer to the document ("REFER TO THE GEOTECHNICAL REPORT" says it exists, not that it is here). None:
    not a claim about a document being in the set."""
    if not _is_document(claim["subject"]) or claim["verb"] in ("referenced", "mentioned", "reference", "mention", "cited"):
        return None
    if not (_PRESENCE.search(f"{claim['verb']} {claim.get('place')} {claim['sentence']}")
            or claim["verb"] in ("in the set", "find", "locate", "see")):
        return None
    from agent_v2 import textsearch
    terms = textsearch.compile_terms({**sub, "mark_forms": {}})
    need = [t for t in _required(sub) if t.lower() not in _DOC_NOUNS] or _required(sub)
    names = []
    try:
        from project_record import inputs
        for e in inputs.project(project_dir).get("source_files") or []:
            if isinstance(e, dict) and e.get("name"):
                names.append(("uploaded file", str(e["name"]),
                              f"{e['name']} ({e.get('document_role') or e.get('kind') or 'file'})"))
    except Exception:   # noqa: BLE001 - no file list: only the record's titles are judged
        pass
    for k, e in ((rec or {}).get("entities") or {}).items():
        if e.get("kind") == "sheet" and (e.get("facts") or {}).get("title"):
            f = e["facts"]
            names.append(("sheet title", str(f["title"]), f"{f.get('number') or k[6:]} {f['title']}"))
    hits = [{"kind": kind, "sheet": "", "text": label} for kind, name, label in names
            if _prints(re.sub(r"[_\-.]+", " ", name), terms, need)]
    return {"passages": hits[:ABSENCE_PASSAGES],
            "why": "a file or sheet of the set is that document" if hits else "the set can only refer to it: not uploaded"}


def _alternatives(claim: dict, passages: list) -> list[dict]:
    """For "the only X is Y": passages printing X with another mark of Y's family (HW-2 for HW-1) or another qualifier
    word before X than Y's (SIDEWALL HEAD for "the pendent head")."""
    val = claim.get("value") or ""
    vmarks = re.findall(r"\b([A-Z]{1,5})-?(\d{1,3}[A-Z]?)\b", val.upper())
    vwords = {re.sub(r"[^A-Z]", "", w)[:5] for w in val.upper().split() if len(re.sub(r"[^A-Z]", "", w)) >= 3}
    noun = [w.upper() for w in re.findall(r"[A-Za-z]{3,}", claim["subject"])]
    out = []
    for p in passages:
        up = " ".join(str(p.get("text") or "").upper().split())
        alt = ""
        for pre, num in vmarks:
            for m in re.finditer(r"(?<![A-Z0-9])" + re.escape(pre) + r"[-\s.]?(\d{1,3}[A-Z]?)(?![A-Z0-9])", up):
                if m.group(1).lstrip("0") != num.lstrip("0"):
                    alt = m.group(0)
                    break
            if alt:
                break
        printed_value = vwords and all(re.search(r"(?<![A-Z])" + re.escape(v), up) for v in vwords)
        if not alt and not vmarks and noun and not printed_value:
            # a passage that prints the claimed value itself describes it ("RECIRCULATING RANGE HOOD. BROAN GLACIER"):
            # its other words are that item's qualifiers, not another type
            head = re.escape(noun[-1][:4])
            for m in re.finditer(r"(?<![A-Z])" + head, up):
                lead = [w.strip("-,.:;/()") for w in up[max(0, m.start() - 40):m.start()].split()][-3:]
                mods = [w for w in lead if w and w.isalpha() and len(w) >= 3 and w not in _ONLY_STOP
                        and w[:4] not in {n[:4] for n in noun}]
                if mods and not any(w[:5] in vwords for w in lead):
                    alt = mods[-1]
                    break
        if alt:
            out.append({**p, "alternative": alt})
    return out


SCANNED_NAMED = 6        # scanned sheets named in a check's why, note and caveat
_SCAN_QUALIFIED = re.compile(r"\b(?:scan(?:ned|s)?|raster|images?|not\s+(?:text[- ]?)?(?:indexed|searchable|readable))\b",
                             re.I)


def scanned_sheets(rec: dict | None) -> list[dict]:
    """The set's sheets whose raster regions hold drawing text the index never read ({sheet_id, number, discipline,
    kind, unread_fraction, unread_regions}; project_record/text_coverage.py), largest unread share first."""
    out = {}
    plans = (((rec or {}).get("parts") or {}).get("plans") or {})
    for s in (plans.get("text_coverage") or {}).get("scanned") or []:
        if isinstance(s, dict) and s.get("sheet_id"):
            out[s["sheet_id"]] = dict(s)
    for k, e in ((rec or {}).get("entities") or {}).items():
        cov = ((e.get("facts") or {}).get("text_coverage") or {}) if e.get("kind") == "sheet" else {}
        if cov.get("scanned"):
            f = e.get("facts") or {}
            row = out.setdefault(k[6:], {"sheet_id": k[6:], "number": f.get("number") or "",
                                         "discipline": f.get("discipline") or "", "kind": cov.get("kind") or "",
                                         "unread_fraction": cov.get("unread_fraction", 0.0)})
            row["unread_regions"] = cov.get("unread_regions") or []
    return sorted(out.values(), key=lambda s: -float(s.get("unread_fraction") or 0))


def _scanned_in_scope(rec: dict | None, scope: str, place_sheets: set, disc_of) -> list[dict]:
    """The scanned sheets an absence claim of this scope covers: the whole set, the drawings, the notes or the
    schedules (any of them may be raster), one discipline's sheets, or the sheets the claim names. The specifications
    are books, not sheets: none."""
    from project_record.schema import canonical
    if scope == "spec":
        return []
    out = []
    for s in scanned_sheets(rec):
        num = s.get("number") or ""
        if place_sheets and canonical(num) not in place_sheets:
            continue
        if scope.startswith("sheet:") and not place_sheets and canonical(num) != canonical(scope[6:]):
            continue
        if scope.startswith("discipline:") and (disc_of(num) or s.get("discipline") or "") != scope.split(":", 1)[1]:
            continue
        out.append(s)
    return out


_HOST_TITLE = re.compile(r"\b(?:SCHEDULES?|LEGENDS?|NOTES|SPECIFICATIONS?|DETAILS?|DIAGRAMS?|RISERS?)\b")


def _could_hold(s: dict, claim: dict, rec: dict | None) -> bool:
    """A scanned sheet that could print what the claim says is absent: its title shares a word of the subject, it is
    the trade's own sheet, or it is a schedules / legend / notes / details sheet of a trade (never a general
    reference sheet of UL listings or a site plan's code excerpt for a casework shelf count)."""
    e = ((rec or {}).get("entities") or {}).get(f"sheet:{s.get('sheet_id')}") or {}
    f = e.get("facts") or {}
    title = " ".join([str(f.get("title") or ""), *[str(t) for t in (f.get("view_titles") or [])[:6]]]).upper()
    if not title.strip():
        return True         # no title read: the sheet cannot be ruled out
    subj = set(_content(claim.get("subject") or ""))
    if subj & set(_content(title)):
        return True
    disc = s.get("discipline") or f.get("discipline") or ""
    said = f"{claim.get('subject') or ''} {claim.get('sentence') or ''}".lower()
    if disc and any(re.search(r"\b" + re.escape(t) + r"\b", said) and d == disc for t, d in _TRADE_TERMS.items()):
        return True
    return bool(_HOST_TITLE.search(title)) and disc not in ("general", "")


def _scanned_label(s: dict) -> str:
    return str(s.get("number") or s.get("sheet_id") or "")


def check_absence(reply: str, project_id: str | None, results=(), *, rec: dict | None = None, project_dir=None,
                  sheet_nos=(), search=None) -> dict:
    """The reply's absence claims checked against the set: {"claims": n, "checked": [{subject, kind, scope, decision,
    why, passages}], "contradicted": [claim + its passages]}. At most MAX_ABSENCE_CLAIMS are checked, with one bounded
    full-text search each (none for a sheet or document claim); never raises.

    A claim no passage contradicts whose scope holds scanned sheets (raster regions the index never read:
    project_record/text_coverage.py) is "unverified", not "stands": the set's text was not all read, so the absence
    cannot be established. Listed in "unverified" (claim + its "scanned" sheets) unless the reply already names those
    sheets."""
    out = {"checked": [], "contradicted": [], "unverified": [], "claims": 0}
    try:
        claims = absence_claims(reply)
    except Exception:   # noqa: BLE001 - the check never fails the turn
        import logging
        logging.getLogger("spline").warning("absence check: claim extraction failed", exc_info=True)
        return out
    out["claims"] = len(claims)
    if not claims or not (project_id or project_dir):
        return out
    from pathlib import Path
    from agent_v2 import textsearch
    from agent_v2.record import _prefix_discipline
    from project_record.schema import canonical
    try:
        if project_dir is None:
            import store
            project_dir = store.PROJECTS_DIR / project_id
        project_dir = Path(project_dir)
        if rec is None:
            if project_id:
                from agent_v2.record import _record_doc
                rec = _record_doc(project_id)
            else:
                from project_record import storage
                rec = storage.load(project_dir) or {}
    except Exception:   # noqa: BLE001 - no record: sheets are judged from the sheet numbers given, text still searched
        rec = rec or {}
    uploaded, _listed = _sheet_inventory(rec, sheet_nos)
    from agent_v2 import retrieval
    # printed lines, judged one by one: never a page window joining unrelated neighbours
    search = search or (lambda *a, **k: retrieval.search(*a, **k, windows=False))
    for claim in claims[:MAX_ABSENCE_CLAIMS]:
        entry = {"subject": claim["subject"], "kind": claim["kind"], "scope": claim["scope"],
                 "sentence": claim["sentence"][:200]}
        out["checked"].append(entry)
        try:
            got = _check_sheet_claim(claim, rec, sheet_nos) if claim["kind"] != "only" else None
            searched, place_sheets = False, set()
            sub = _subject(claim["subject"], project_id) if got is None else {}
            if got is None:
                got = _check_document_claim(claim, project_dir, rec, sub)
            if got is None:
                props = []
                if claim["kind"] != "only":
                    sub, props = _split_properties(sub)
                need = _required(sub)
                where = f"{claim.get('place')} " + (claim["sentence"] if claim["kind"] == "only" else "")
                place_sheets = {canonical(t) for t in re.findall(_SHEET_TOKEN, where) if canonical(t) in uploaded}
                if claim["scope"].startswith("sheet:") and canonical(claim["scope"][6:]) in uploaded:
                    place_sheets.add(canonical(claim["scope"][6:]))
                generic = not (sub.get("marks") or sub.get("refs") or sub.get("words"))
                trade_work = _TRADE_WORK.match(claim["subject"])
                work_ok = None
                if trade_work and (not need or generic):
                    # "no lighting work is shown": a note printing the trade's word with a work verb is that work
                    sub = _subject(trade_work.group("trade"), project_id)
                    sub["words"] = list(dict.fromkeys([*sub.get("words", []), *sub.get("common", []),
                                                       trade_work.group("trade").lower()]))
                    sub["common"] = []
                    need, generic = _required(sub), False
                    work_ok = _WORK_VERB.search
                if not need or (generic and not place_sheets and claim["scope"] in ("all", "drawings")):
                    entry.update(decision="skipped", why="the subject has no distinctive word or mark to search for",
                                 passages=0)
                    continue
                terms = textsearch.compile_terms({**sub, "mark_forms": sub.get("mark_forms") or {}})
                part_ok = _part_check(props, claim.get("predicate") or "", bool(claim.get("blank")), terms, need)
                # the property and predicate words rank the search's passages; they are not required words of it
                extra = [w for w in [*props, claim.get("predicate") or ""] if w and w not in sub.get("common", [])]
                ranked = {**sub, "common": [*(sub.get("common") or []), *extra]} \
                    if extra and (sub.get("words") or sub.get("marks") or sub.get("refs")) else sub
                ts = search(project_id, {**ranked, "sheets": sorted(place_sheets)}, project_dir=project_dir, rec=rec,
                            limit=24)
                entry["terms"] = need
                if props or claim.get("predicate"):
                    entry["parts"] = [*props, *([claim["predicate"]] if claim.get("predicate") else [])]
                entry["expanded"] = textsearch.expansion(sub)       # the concept map's printed spellings searched
                entry["partial"] = bool(ts.get("partial"))
                mention = bool(re.match(r"(?:mention|referenc|refer|address|discuss|cover|say|said|talk|touch)",
                                        claim.get("verb") or "", re.I))
                found = [p for p in ts.get("passages") or [] if not _term_list(str(p.get("text") or ""))
                         and _prints(str(p.get("text") or ""), terms, _sheet_need(need, p, _prefix_discipline), mention)
                         and (part_ok is None or part_ok(str(p.get("text") or ""))
                              # how the thing is fastened or held ("anchored"): a detail prints it in the callouts
                              # beside the thing's own; a property's value or a blank field is the thing's line only
                              or bool(p.get("nearby")) and not props and not claim.get("blank")
                              and part_ok(f"{p.get('text')} / {p.get('nearby')}"))
                         and (work_ok is None or work_ok(str(p.get("text") or "").upper()))
                         and _in_scope(p, claim["scope"], place_sheets, _prefix_discipline)]
                if claim["scope"] in ("all", "drawings", "note") or place_sheets:
                    found += [p for p in _result_passages(results, terms, need, part_ok)
                              if _in_scope(p, "note" if claim["scope"] == "note" else claim["scope"]
                                           if claim["scope"].startswith("sheet:") else "all", place_sheets, _prefix_discipline)]
                if re.search(r"\b(?:further|other|else|additional|more|another)\b",
                             claim["sentence"][:max(0, claim["sentence"].lower().find(claim["subject"].split()[0].lower()))],
                             re.I):
                    # "nothing gives any further X": the sheets the reply already cites for it are not a contradiction
                    cited = {canonical(t) for t in re.findall(_SHEET_TOKEN, _prose(reply))}
                    found = [p for p in found if canonical(p.get("sheet") or "") not in cited]
                if found:
                    # passages in the sentence's own context first; a listed claim's member counts only those (its
                    # siblings' words excluded). Others are marked: about another item, used only if they answer it
                    # (never a lighting schedule's sizes recited for "no nameplate size is printed")
                    siblings = " ".join(c["subject"] for c in claims if c["span"] == claim["span"])
                    ctx = _in_context(claim["sentence"], {**claim, "subject": siblings, "passages": found})
                    if claim.get("member"):
                        found = ctx
                    elif ctx:
                        found = [*ctx, *[{**p, "context": "other"} for p in found if p not in ctx]]
                    else:
                        found = [{**p, "context": "other"} for p in found]
                printed = bool(found)
                if claim["kind"] == "only":
                    found = _alternatives(claim, found)
                # quoted around what they print (a long schedule row is cut where the subject is)
                near = [t for t in terms if t[1] in need]
                found = [{**p, "text": textsearch._window(str(p.get("text") or ""), near, 260)} for p in found]
                searched = True
                got = {"passages": found, "why": "passages print the subject" if found else
                       "the passages print no other one" if printed else
                       "no indexed text prints the subject" if not ts.get("partial") else
                       "no passage within the bounded search prints the subject"}
                if found:
                    left = _attributed(reply, claim, found, terms, need)
                    if not left:
                        entry.update(decision="stands", why="the reply itself gives the passages' sheet for the subject",
                                     passages=len(found))
                        continue
                    got["passages"] = left
            passages = _dedupe(got["passages"])[:ABSENCE_PASSAGES]
            entry.update(decision="contradicted" if passages else "stands", why=got["why"], passages=len(passages))
            if passages:
                out["contradicted"].append({**claim, "passages": passages, **({"parts": entry["parts"]} if entry.get("parts") else {})})
            elif searched:
                # nothing indexed prints it, but the scope holds sheets whose drawing text was never read
                scans = [x for x in _scanned_in_scope(rec, claim["scope"], place_sheets, _prefix_discipline)
                         if place_sheets or _could_hold(x, claim, rec)]
                # a reply that already names the sheets as images / not indexed has qualified its claim
                named = {canonical(t) for t in re.findall(_SHEET_TOKEN, _prose(reply))} \
                    if _SCAN_QUALIFIED.search(reply) else set()
                left = [x for x in scans if canonical(_scanned_label(x)) not in named]
                if left:
                    labels = [_scanned_label(x) for x in left[:SCANNED_NAMED]]
                    more = f" and {len(left) - len(labels)} more" if len(left) > len(labels) else ""
                    entry.update(decision="unverified", scanned=[_scanned_label(x) for x in left],
                                 why=f"{got['why']}, but {', '.join(labels)}{more} in its scope "
                                     f"{'is a raster image' if len(left) == 1 else 'are raster images'} whose drawing "
                                     "text is not indexed")
                    out["unverified"].append({**claim, "scanned": left})
        except Exception as error:   # noqa: BLE001 - a failed check leaves the claim as written, said in the trace
            import logging
            logging.getLogger("spline").warning("absence check failed for %r", claim["subject"], exc_info=True)
            entry.update(decision="error", why=f"{type(error).__name__}: {str(error)[:160]}", passages=0)
    if len(claims) > MAX_ABSENCE_CLAIMS:
        out["not_checked"] = [c["subject"] for c in claims[MAX_ABSENCE_CLAIMS:]]
    return out


def _dedupe(passages: list) -> list:
    out, seen = [], set()
    for p in passages:
        k = re.sub(r"[^A-Z0-9]", "", str(p.get("text") or "").upper())[:120]
        if k and k not in seen:
            seen.add(k)
            out.append(p)
    return out


def _where(p: dict) -> str:
    if p.get("sheet"):
        return str(p["sheet"])
    if p.get("section"):
        return f"spec section {p['section']}"
    return str(p.get("title") or p.get("sheet_id") or p.get("kind") or "the set")


def _short(text: str, limit: int = 220) -> str:
    t = " ".join(str(text or "").split())
    return t if len(t) <= limit else t[:limit].rsplit(" ", 1)[0] + "…"


def absence_note(found: list[dict]) -> str:
    """The one repair round: each contradicted claim with the passages (sheet + text) that print its subject."""
    parts = []
    for c in found:
        lines = "; ".join(f"{_where(p)} ({p.get('kind')}{', about another item?' if p.get('context') == 'other' else ''}): "
                          f"\"{_short(p.get('text'))}\""
                          + (f" with the callouts beside it \"{_short(p['nearby'])}\"" if p.get("nearby") else "")
                          for p in c["passages"])
        what = f"other {c['subject']} than {c.get('value')}" if c["kind"] == "only" else c["subject"]
        parts.append(f"you wrote \"{_short(c['sentence'], 200)}\", but the set prints {what}: {lines}")
    return ("[OpenTakeoff] Before this is shown: your answer says the set lacks something it prints — " + " | ".join(parts)
            + ". Those passages are the source. Correct each of those statements: say what the set prints and quote the "
            "passage with its sheet or section; if a passage does not answer what was asked, say exactly what it does "
            "print — but a passage marked 'about another item?' that is not about the item asked does not count: then "
            "keep your statement for that item, say the indexed text does not show it, and do not recite that passage. "
            "Keep everything else. The person has not seen that draft: write the answer again as if for the first "
            "time (no mention of a correction). Call a tool only if you need a result you do not have.")


def _scanned_union(unverified: list[dict]) -> list[dict]:
    seen = {}
    for c in unverified:
        for x in c.get("scanned") or []:
            seen.setdefault(x.get("sheet_id") or _scanned_label(x), x)
    return list(seen.values())


def _crop_text(x: dict) -> str:
    regions = x.get("unread_regions") or []
    if x.get("kind") != "regions" or not regions:
        return ""
    b = regions[0]
    return f", crop x0={b[0]:.2f} y0={b[1]:.2f} x1={b[2]:.2f} y1={b[3]:.2f}"


def scanned_note(unverified: list[dict]) -> str:
    """The repair round for absence claims made over sheets whose drawing text was never read: look at them, or say
    the indexed text does not show it and name them."""
    sheets = _scanned_union(unverified)
    named = sheets[:SCANNED_NAMED]
    looks = "; ".join(f"{_scanned_label(x)} (get_sheet_image sheet_id \"{x.get('sheet_id')}\"{_crop_text(x)})" for x in named)
    more = f" and {len(sheets) - len(named)} more" if len(sheets) > len(named) else ""
    claims = " | ".join(f"\"{_short(c['sentence'], 160)}\"" for c in unverified[:4])
    return ("[OpenTakeoff] Before this is shown: your answer says the set does not print something (" + claims + "), "
            "but that cannot be established over " + ", ".join(_scanned_label(x) for x in named) + more + ": "
            + ("it is" if len(sheets) == 1 else "they are") + " scanned or raster images whose drawing text is not "
            "indexed, so neither the record nor the text search has read " + ("it" if len(sheets) == 1 else "them")
            + ". Either look at " + ("it" if len(sheets) == 1 else "them") + " (" + looks + ") and answer from what is "
            "printed there, or say that the indexed text does not show it and name those sheets as not text-searchable. "
            "Never say it is not printed anywhere in the set. Keep everything else. The person has not seen that draft: "
            "write the answer again as if for the first time (no mention of a correction).")


def scanned_caveat(unverified: list[dict]) -> str:
    """The one line added in code (no model to repair) under an absence claim made over unread sheets."""
    sheets = _scanned_union(unverified)
    labels = [_scanned_label(x) for x in sheets[:SCANNED_NAMED]]
    more = f" and {len(sheets) - len(labels)} more" if len(sheets) > len(labels) else ""
    return (f"Not verified on {', '.join(labels)}{more}: "
            + ("that sheet is a scanned image" if len(sheets) == 1 else "those sheets are scanned images")
            + " whose drawing text is not indexed, so it may be printed there.")


_GENERIC_CONTEXT_WORDS = ("set sets sheet sheets drawing drawings plan plans page pages text indexed index record note notes "
                          "callout callouts schedule schedules cell cells search searched find found print printed prints "
                          "show shown shows give given gives state stated list listed specify specified project document "
                          "documents anywhere anything nothing none only also other same entry entries item items value "
                          "values information detail details number numbers hold holds holding contain contains ask "
                          "look further want need see check read tell help more would could should will might want "
                          "say says said mention mentions mentioned include includes included name names named "
                          "row rows column columns table tables section sections legend legends total all every each "
                          "searched checked read reading looked")


def _in_context(sentence: str, claim: dict) -> list:
    """The claim's passages that share a content word of the sentence besides the subject's and the documents'."""
    subj = set(_content(f"{claim.get('subject') or ''} {claim.get('value') or ''}"))
    ctx = set(_content(_prose(sentence))) - subj - set(_content(_GENERIC_CONTEXT_WORDS))
    if not ctx:
        return list(claim.get("passages") or [])      # the sentence says nothing else: the subject is the context
    return [p for p in claim.get("passages") or [] if ctx & set(_content(str(p.get("text") or "")))]


def _strong_subject(c: dict) -> bool:
    """A subject code may answer for: two content words, or a mark or reference (a tag, a sheet, a section)."""
    subj = str(c.get("subject") or "")
    return len(set(_content(subj))) >= 2 or bool(_MARK_TOKEN.search(subj) or re.search(r"\d", subj))


def _rewrite_ok(c: dict, p: dict) -> bool:
    """Whether code may write the passage over the sentence: a specific subject, and for a property claim ("no fastener
    size or spacing") a value of that property printed in the passage, not the word alone."""
    if not _strong_subject(c):
        return False
    props = [w for w in (c.get("parts") or []) if w in _PROPERTY_VALUE]
    text = " ".join(f"{p.get('text') or ''} {p.get('nearby') or ''}".upper().split())
    return all(re.search(_PROPERTY_VALUE[w], text) for w in props)


def absence_replace(reply: str, found: list[dict]) -> str:
    """The offending sentences (or table cells) replaced in code by what the set prints, with sheet and passage."""
    edits = []
    for c in found:
        a, b = c["span"]
        if reply[max(0, a - 1):a] == "|" or (a and reply[:a].rstrip(" ").endswith("|")):
            p = c["passages"][0]
            edits.append((a, b, f" {_where(p)}: \"{_short(p.get('text'), 100)}\" "))
            continue
        # written in code (no model to judge it): only a passage that shares the sentence's own context, one of them
        # ("no conduit size for the poke-thrus" is not answered by the feeder schedule's conduit column)
        passages = _in_context(reply[a:b], c)
        if not passages or not _strong_subject(c):
            continue            # a one-word subject ("flush", "density") is the model's to judge, never code's
        p = passages[0]
        if not _rewrite_ok(c, p):
            # a weaker match (round 8: "The set does print fastener size or spacing: G001 — <a wall-backing note>"):
            # the model's sentence stays, with a pointer to the passage for the person to check
            body = reply[a:b].rstrip()
            tail = reply[a:b][len(body):]
            edits.append((a, b, body + f" _(check {_where(p)}: its text mentions {c['subject']})_" + tail))
            continue
        if c["kind"] == "only":
            lines = [f"The set also prints other {c['subject']} than {c.get('value')}: {_where(p)} — "
                     f"\"{_short(p.get('text'))}\""]
        else:
            lines = [f"The set does print {c['subject']}: {_where(p)} — \"{_short(p.get('text'))}\""]
        lead = re.match(r"\s*(?:[-*•]\s+|\d+[.)]\s+)?", reply[a:b]).group(0)
        tail = reply[a:b][len(reply[a:b].rstrip()):]
        edits.append((a, b, lead + " ".join(lines) + tail))
    text, last = reply, len(reply) + 1
    for a, b, new in sorted(set(edits), key=lambda e: e[0], reverse=True):
        if b > last:
            continue                 # two claims in one sentence: the sentence is replaced once
        text = text[:a] + new + text[b:]
        last = a
    return text


def absence_event(res: dict, **extra) -> dict:
    """The per-turn record of the absence check (log line and trace event)."""
    return {"claims": res.get("claims", 0), "contradicted": len(res.get("contradicted") or []),
            "unverified": len(res.get("unverified") or []),
            "checked": [{k: c.get(k) for k in ("subject", "kind", "scope", "decision", "why", "passages", "scanned")
                         if k != "scanned" or c.get(k)}
                        for c in res.get("checked") or []],
            **({"not_checked": res["not_checked"]} if res.get("not_checked") else {}), **extra}


# ── polarity: a paraphrase that inverts its source (2026-10-28) ─────────────────────────────────────────────────────────
# Live: "ADJUST UTILITY LIDS FLUSH WITH NEW CONCRETE" came back as "do not adjust utility lids". A reply sentence that
# paraphrases a passage, note or clause this turn's tools returned (its key verb and object: most of the source's
# leading content words) must keep the source's polarity (do not / shall not / no / never / except vs affirmative).

_NEGATION = re.compile(r"\b(?:not|no|never|none|nor|except|excluding|without|prohibited|avoid|n\.?i\.?c)\b|n't\b", re.I)
_NOT_SOURCE = frozenset({"query", "q", "say", "missing", "searched", "looked_in", "not_searched", "suggestions", "next_read",
                         "why", "asked_name", "want", "topic", "topics", "do_not_guess", "terms", "matched", "status",
                         "error", "relevance", "record_state", "coverage", "instructions", "hint"})
_FUNCTION_WORDS = frozenset("""
the a an and or of to in on at by for with from into onto as is are was were be been being this that these those it its
shall will would should must may might can could do does did not no never none nor all any each every per where when
which who what than then there here so such also only new existing see refer typ typical provide install note notes
you your we our they their them i me my please have has had just more most other
""".split())


def _content(text: str) -> list[str]:
    from agent_v2.textsearch import _stem
    return [_stem(w)[:6] for w in re.findall(r"[A-Za-z][A-Za-z'-]{2,}", str(text or ""))
            if w.lower().strip("'") not in _FUNCTION_WORDS and not w.lower().endswith("n't")]


def _sources(results) -> list[dict]:
    """Printed-looking strings of this turn's results (a note, a clause, a passage), split into clauses, each with the
    sheet of the object that holds it."""
    out, seen = [], set()

    def walk(x, sheet="", depth=0):
        if depth > 10 or len(out) > 400:
            return
        if isinstance(x, dict):
            here = str(x.get("sheet") or x.get("sheet_no") or x.get("sheet_number") or x.get("section") or sheet or "")
            for k, v in x.items():
                if k in _NOT_SOURCE or str(k).startswith("_"):
                    continue
                if isinstance(v, str):
                    if " · " in v or v.count(":") > 2:
                        continue        # a schedule row's cells, not a sentence that can be paraphrased
                    for clause in re.split(r"(?<=[.;])\s+|\s+/\s+|\n+", v):
                        c = " ".join(clause.split())
                        if len(c) >= 12 and len(set(_content(c))) >= 2 and c.upper() not in seen:
                            seen.add(c.upper())
                            out.append({"text": c, "sheet": here})
                else:
                    walk(v, here, depth + 1)
        elif isinstance(x, (list, tuple)):
            for v in x:
                walk(v, sheet, depth + 1)
    for r in results or ():
        walk(_json(r))
    return out


def _negated_near(sentence: str, words: set) -> bool:
    """A negation in the reply sentence that governs a paraphrased word: at most three words before one ("do not adjust
    the lids", "should not be adjusted", "no common neutrals"). A negation of another predicate ("the basement is not
    part of the work and remains") does not."""
    from agent_v2.textsearch import _stem
    toks = list(re.finditer(r"[A-Za-z][A-Za-z'.-]*", sentence))
    idx = [i for i, t in enumerate(toks) if _stem(t.group(0).strip(".'"))[:6] in words]
    negs = [j for j, t in enumerate(toks) if _NEGATION.search(t.group(0))]
    return any(0 < i - j <= 3 for j in negs for i in idx)


def polarity_mismatches(reply: str, results) -> list[dict]:
    """Reply sentences that paraphrase a source clause of this turn's results with the opposite polarity:
    [{kind: "polarity", sentence, span, source, sheet}]. A paraphrase shares at least three content words with the clause,
    its first (the verb of a printed instruction)
    and another of its first four (the object), and most of the clause's content words."""
    sources = _sources(results)
    if not sources or not reply:
        return []
    text = _prose(reply)
    found = []
    for sm in re.finditer(r"[^.!?\n]+[.!?]*", text):
        sent = sm.group(0)
        if len(sent.strip()) < 12 or sent.rstrip().endswith("?"):
            continue
        rw = set(_content(sent))
        if len(rw) < 3:
            continue
        best = None
        for src in sources:
            sw = _content(src["text"])
            shared = rw & set(sw)
            if (len(shared) < min(3, len(set(sw))) or sw[0] not in shared or len(set(sw[:4]) & shared) < 2
                    or len(shared) < 0.6 * len(set(sw))):
                continue
            score = (len(shared), len(shared) / len(set(sw)))     # the fullest paraphrase first
            if best is None or score > best[0]:
                best = (score, src, shared)
        if not best:
            continue
        _s, src, shared = best
        if _negated_near(sent, shared) != _negated_near(src["text"], shared):
            found.append({"kind": "polarity", "sentence": " ".join(reply[sm.start():sm.end()].split()),
                          "span": (sm.start(), sm.end()), "source": src["text"], "sheet": src["sheet"]})
    return found


def polarity_note(found: list[dict]) -> str:
    items = " | ".join(f"you wrote \"{_short(f['sentence'], 200)}\", but the source"
                       + (f" ({f['sheet']})" if f.get("sheet") else "") + f" says verbatim: \"{_short(f['source'], 300)}\""
                       for f in found)
    return ("[OpenTakeoff] Before this is shown: your answer reverses what the source says — " + items + ". Restate each "
            "of those exactly as the source says it (quote it, with its sheet), keeping its polarity (do / do not); keep "
            "everything else. The person has not seen that draft: write the answer again as if for the first time (no "
            "mention of a correction).")


def polarity_replace(reply: str, found: list[dict]) -> str:
    """Each inverted sentence replaced in code by the verbatim source and its sheet."""
    text = reply
    for f in sorted(found, key=lambda f: f["span"][0], reverse=True):
        a, b = f["span"]
        src = set(_content(f.get("source") or ""))
        sent = set(_content(text[a:b]))
        if len(src) < 5 or len(src & sent) < 0.5 * min(len(src), len(sent) or 1):
            continue        # a bare label ("EXPANSION JOINT COVER PLATE,") or another statement: never written over it
        lead = re.match(r"\s*(?:[-*•]\s+|\d+[.)]\s+)?", text[a:b]).group(0)
        tail = text[a:b][len(text[a:b].rstrip()):]
        where = f" ({f['sheet']})" if f.get("sheet") else ""
        text = text[:a] + lead + f"The set says: \"{f['source']}\"{where}." + tail + text[b:]
    return text


def source_check(reply: str, project_id: str | None, results=(), *, polarity: bool = True, question: str = "",
                 looked: bool = False, **kw) -> dict:
    """The checks of the reply against the set's own words: {"absence": check_absence result, "polarity": [...],
    "quotes": [...] (quote_check; not when the model looked at a sheet image this turn: it may quote what it read
    there), "found": bool}. Never raises."""
    absence = check_absence(reply, project_id, results, **kw) if reply else {"checked": [], "contradicted": [], "claims": 0}
    try:
        quotes = [] if looked else quote_check(reply, project_id, results, question=question,
                                               project_dir=kw.get("project_dir"))
    except Exception:   # noqa: BLE001 - the check never fails the turn
        import logging
        logging.getLogger("spline").warning("quote check failed", exc_info=True)
        quotes = []
    try:
        polarity = polarity_mismatches(reply, results) if reply and polarity else []
    except Exception:   # noqa: BLE001 - the check never fails the turn
        import logging
        logging.getLogger("spline").warning("polarity check failed", exc_info=True)
        polarity = []
    # a sentence both checks flag is corrected once, by the absence check
    spans = [c["span"] for c in absence["contradicted"]]
    polarity = [p for p in polarity if not any(a < p["span"][1] and p["span"][0] < b for a, b in spans)]
    return {"absence": absence, "polarity": polarity, "quotes": quotes,
            "found": bool(absence["contradicted"] or polarity or absence.get("unverified") or quotes)}


def source_note(res: dict) -> str:
    notes = []
    if res["absence"]["contradicted"]:
        notes.append(absence_note(res["absence"]["contradicted"]))
    if res["polarity"]:
        notes.append(polarity_note(res["polarity"]))
    if res["absence"].get("unverified"):
        notes.append(scanned_note(res["absence"]["unverified"]))
    if res.get("quotes"):
        notes.append(quote_note(res["quotes"]))
    for i in range(1, len(notes)):
        notes[i] = notes[i].replace("[OpenTakeoff] Before this is shown: your", "Also, your", 1)
    return "\n\n".join(notes)


def source_replace(reply: str, res: dict) -> str:
    """Absence claims, then inverted paraphrases, replaced in code (spans are of ``reply``; latest first)."""
    edits = [("a", c) for c in res["absence"]["contradicted"]] + [("p", p) for p in res["polarity"]]
    text, last = reply, len(reply) + 1
    for kind, item in sorted(edits, key=lambda e: e[1]["span"][0], reverse=True):
        if item["span"][1] > last:
            continue
        text = absence_replace(text, [item]) if kind == "a" else polarity_replace(text, [item])
        last = item["span"][0]
    unverified = res["absence"].get("unverified") or []
    if unverified:
        # the claim is kept as written; one line under its paragraph names the sheets it could not be checked on
        caveat = scanned_caveat(unverified)
        anchor = max(unverified, key=lambda c: c["span"][1])
        sentence = reply[anchor["span"][0]:anchor["span"][1]].strip()
        at = text.find(sentence) if sentence else -1
        end = text.find("\n\n", at + len(sentence)) if at >= 0 else -1
        if at < 0 or end < 0:
            text = text.rstrip() + "\n\n" + caveat
        else:
            text = text[:end] + "\n\n" + caveat + text[end:]
    if res.get("quotes"):
        text = quote_mark(text, res["quotes"])
    return text


def source_event(res: dict, **extra) -> dict:
    """The per-turn record of the checks (log line and trace event)."""
    return {**absence_event(res["absence"]), "polarity": [{"sentence": p["sentence"][:160], "source": p["source"][:160],
                                                           "sheet": p.get("sheet")} for p in res["polarity"]],
            "quotes": [{"quote": q["quote"][:160], "missing": [m[:120] for m in q["missing"]]} for q in res.get("quotes") or []],
            **extra}


# ── omissions: the answer leaves out what this turn's results print for the question (2026-10-28) ────────────────────
# Live grading of 271 held-out questions: the largest remaining failure was omission — the record composite or the
# full-text passages handed to the model held the facts that answer the question, and the reply left key ones out (a
# second schedule row, a model number, a dimension, a rating, a member of a list) or buried them under unrelated text.
# Checked in code for every set and trade: the answer-bearing evidence of this turn's results (schedule rows, record facts,
# passages, requirement statements on the question's subject: agent_v2.record.subject_terms and the full-text search's
# matching; an off-subject composite is never evidence), at most MAX_OMISSION_ITEMS, and its answer values (the row's
# marks, model / catalog tokens, makers, dimensions and ratings with units, the cells the question names) compared with the
# reply, normalized. A whole item the reply never mentions, or an answer value missing from an item it does mention, is an
# omission: one repair round shared with the source check, then an "Also printed:" list appended in code.

MAX_OMISSION_ITEMS = 8
OMISSION_VALUES = 4            # values named per omitted item
OMISSION_NOTE_CHARS = 1600

_OMIT_SKIP = frozenset({"source", "sources", "abbreviations", "conflicts", "near_keys", "region", "relevant_pages",
                        "next_read", "lines", "near", "candidates", "links", "coverage", "drawing_citations",
                        "row_count_check", "bbox_norm", "suggestions", "headers", "keys", "words", "terms", "matched",
                        "query", "q", "say", "missing", "searched", "not_searched", "looked_in", "why", "want", "topic",
                        "topics", "relevance", "off_subject_result", "record_state", "record_built_at", "status", "error",
                        "instructions", "hint", "do_not_guess", "asked_name", "matched_by", "resolved_by", "composite",
                        "levels_asked", "sheets_why", "index_note", "candidates_note", "offer_sheet", "dropped_by_units"})
_KEY_HEADER = re.compile(r"^(?:MARK|ITEM|TAG|TYPE|KEY|SYMBOL|NO\.?|NUMBER|CODE|ID|SET|FIXTURE\s+(?:MARK|TYPE)|DOOR\s+(?:NO\.?|"
                         r"NUMBER|MARK)|ROOM\s+(?:NO\.?|NUMBER)|UNIT|EQUIP(?:MENT)?\s+(?:MARK|TAG|NO\.?))$")
_MODEL_HEADER = re.compile(r"MODEL|CATALOG|\bCAT\b|\bPART\b|SERIES|PRODUCT")
_MAKER_HEADER = re.compile(r"MANUF|\bMFR|\bMFG|\bMAKE\b|BASIS|BRAND|VENDOR|SUPPLIER")
_UNIT_HEADER = re.compile(r"\b(?:KW|KVA|AMPS?|VOLTS?|VOLTAGE|GPM|CFM|HP|MBH|BTUH?|PSF|PSI|WATTS?|LBS?|TONS?|SEER|EER|RATING|"
                          r"RATED|CAPACITY|SIZE|WIDTH|HEIGHT|DEPTH|LENGTH|THICK\w*|DIA\w*|GA|GAUGE|HR|STC|NRC)\b")
_ASK_KIND = (("model", re.compile(r"\bmodels?\b|\bcatalog\b|\bcat\.?\s*(?:no|#)|\bpart\s+(?:no|number)s?\b|\bproducts?\b", re.I)),
             ("maker", re.compile(r"\bmanufacturers?\b|\bmfrs?\b|\bmakes?\b|\bmade\s+by\b|\bbrands?\b|\bwho\s+(?:makes|"
                                  r"manufactures|supplies)\b|\bbasis\s+of\s+design\b|\bsuppliers?\b|\bvendors?\b", re.I)),
             ("dim", re.compile(r"\bsizes?\b|\bsized\b|\bdimension\w*|\bwidths?\b|\bheights?\b|\bdepths?\b|\bthick\w*|"
                                r"\blengths?\b|\bdiameters?\b|\bgauges?\b|\bhow\s+(?:big|wide|tall|deep|long|high|thick)\b",
                                re.I)),
             ("rating", re.compile(r"\brat(?:ing|ings|ed)\b|\bfire\b|\bhours?\b|\bstc\b|\bloads?\b|\bcapacit\w+|\bkw\b|"
                                   r"\bamps?\b|\bamperage\b|\bvolt\w*|\bpsf\b|\bpsi\b|\bgpm\b|\bcfm\b|\bhp\b|\bhorsepower\b|"
                                   r"\btons?\b|\bmbh\b|\bbtu\w*|\befficien\w+|\bseer\b|\bwatt\w*|\blumens?\b|\bpressure\b|"
                                   r"\bflow\b|\bwind\b|\bsnow\b|\bseismic\b", re.I)))
_LIST_ASK = re.compile(r"\b(?:what|which)\s+(?:are|were)\b|\b(?:what|which)(?:'re)?\s+(?:[\w/-]+\s+){0,3}[a-z]{3,}(?<!ss)s\s+"
                       r"(?:are|were|do|does|get|have|go|is)\b|\b(?:list|enumerate)\b|\b(?:all|every|each)\s+(?:of\s+)?(?:the\s+)?"
                       r"[\w-]+|\bwhat(?:'s|\s+is)\s+(?:on|in)\s+the\b.*\bschedule\b|\bschedules?\s*\??\s*$", re.I)
_QUESTION_FORM = re.compile(r"\?\s*$|^\s*(?:(?:ok(?:ay)?|so|and|now|also|then)[,\s]+)?(?:what(?:'s|s)?|which|who|where|when|"
                            r"how|is|are|does|do|did|can|could|list|name|tell|show|give|describe|find|look\s+up)\b", re.I)
_WRITE_ASK = re.compile(r"^\s*(?:please\s+)?(?:take\s*-?\s*off|measure|place|draw|trace|propose|create|add|delete|remove|"
                        r"change|set|export|draft|send|price|run|count\s+(?:the|all|every))\b", re.I)
_PLACEHOLDER_CELL = re.compile(r"^(?:[-–—/.\s]*|N/?A|NONE|TBD|YES|NO|X|EXISTING|EXIST\.?|NEW|SEE\s+.*|PER\s+.*|"
                               r"REFER\s+.*|AS\s+(?:REQ|REQUIRED|SCHEDULED|NOTED|SHOWN)\.?)$", re.I)
_KEY_TOKEN = re.compile(r"(?<![A-Z0-9])(?:[A-Z]{1,5}[\s-]?\d{1,4}[A-Z]{0,3}(?:[.-]\d{1,3}[A-Z]{0,3})*|\d{1,3}[A-Z]{1,4}\d{0,2})"
                        r"(?![A-Z0-9])")
_UNKNOWN_FACT = re.compile(r"value printed without a label|\(unlabeled\)|not legible", re.I)
_BOILERPLATE = re.compile(r"^\s*(?:(?:GENERAL|DEMO(?:LITION)?|SHEET|KEYED|DRAWING|CONSTRUCTION|PROJECT)\s+)+(?:DEMO\s+)?NOTES?\b"
                          r"|^\s*(?:COPYRIGHT|USE\s+OF\s+ARCHITECT)", re.I)


def _canon(text) -> str:
    """A value as compared: upper case, quotes and unit spellings unified (42-inch → 42", 2 hours → 2HR, P.S.F. → PSF),
    no spacing, hyphens or markdown."""
    t = " ".join(str(text or "").upper().split())
    t = re.sub(r"[*_`]", "", t)
    t = re.sub(r"[“”″]|''", '"', t)
    t = re.sub(r"[’′‘]", "'", t)
    t = re.sub(r"(?<=\d)[\s-]*(?:INCH(?:ES)?\b|IN\b\.?)", '"', t)
    t = re.sub(r"(?<=\d)[\s-]*(?:F(?:EE|OO)T\b|FT\b\.?)", "'", t)
    t = re.sub(r"(?<=\d)[\s-]*(?:HOURS?|HRS?)\b\.?", "HR", t)
    t = re.sub(r"(?<=\d)[\s-]*(?:MINUTES?|MINS?)\b\.?", "MIN", t)
    t = re.sub(r"(?<=\d)[\s-]*P\.?\s?S\.?\s?F\b\.?", "PSF", t)
    t = re.sub(r"(?<=\d)[\s-]*P\.?\s?S\.?\s?I\b\.?", "PSI", t)
    t = re.sub(r"(?<=\d)[\s-]*(?:POUNDS?|LBS?)\b\.?", "LB", t)
    t = re.sub(r"(?<=\d)[\s-]*(?:AMPS?|AMPERES?)\b", "A", t)
    t = re.sub(r"(?<=\d)[\s-]*(?:VOLTS?)\b", "V", t)
    t = re.sub(r"(?<=\d)[\s-]*(?:GALLONS?)\b", "GAL", t)
    t = re.sub(r"(?<=\d)[\s-]*(?:GAUGE|GUAGE|GA)\b\.?", "GA", t)
    t = re.sub(r"(?<=\d)[\s-]*(?:KILOWATTS?)\b", "KW", t)
    t = re.sub(r"(?<=\d),(?=\d{3}\b)", "", t)
    return re.sub(r"[\s\-‐-―]", "", t)


def _present(value: str, kind: str, reply_canon: str, reply: str) -> bool:
    """The value is written in the reply (normalized; a mark in any printed spelling; a model by its leading part)."""
    v = _canon(value)
    if not v:
        return True
    if kind == "key":
        from agent_v2.textsearch import _mark_rx
        if re.search(r"\d", value) and re.search(r"[A-Za-z]", value):
            return bool(_mark_rx(value).search(reply))
        alnum = re.sub(r"[^A-Z0-9]", "", v)
        return bool(alnum) and alnum in re.sub(r"[^A-Z0-9]", "", reply_canon)
    if kind == "maker":
        words = [w for w in re.findall(r"[A-Z][A-Z&'.]{2,}", str(value).upper()) if w not in _MAKER_GENERIC]
        return not words or any(re.search(r"(?<![A-Z])" + re.escape(w.strip(".")) + r"(?![A-Z])", reply.upper())
                                for w in words)
    if kind == "model":
        alnum = re.sub(r"[^A-Z0-9]", "", v)
        if alnum and alnum in re.sub(r"[^A-Z0-9]", "", reply_canon):
            return True
        lead = next((alnum[:i] for i in range(6, len(alnum)) if len(re.findall(r"\d", alnum[:i])) >= 3), "")
        return bool(lead) and lead in re.sub(r"[^A-Z0-9]", "", reply_canon)
    rx = (r"(?<![0-9.])" if v[0].isdigit() else "") + re.escape(v) + (r"(?![0-9])" if v[-1].isdigit() else "")
    return bool(re.search(rx, reply_canon))


_MAKER_GENERIC = frozenset("THE AND INC LLC CORP CO COMPANY OR EQUAL APPROVED EQ BY OWNER CONTRACTOR SEE SPEC SPECS NOTE "
                           "NOTES TYPE ALL".split())


def _text_values(text: str, long_ok: bool = True) -> list[tuple[str, str]]:
    up = " ".join(str(text or "").upper().split())
    out = []
    for kind, rx in (("model", _MODEL_VALUE), ("dim", _DIM_VALUE), ("rating", _RATING_VALUE), ("rating", _LOAD_VALUE)):
        for m in re.finditer(rx, up):
            val = m.group(0).strip(" .,;")
            if kind == "model" and re.fullmatch(_SHEET_TOKEN, val):
                continue        # a sheet number, not a product
            if val and (kind, _canon(val)) not in {(k, _canon(x)) for k, x in out}:
                out.append((kind, val))
    return out


def _row_item(cells: dict, ctx: dict, key: str = "") -> dict | None:
    cells = {str(k): " ".join(str(v).split()) for k, v in (cells or {}).items() if str(v or "").strip()}
    if not cells:
        return None
    key_header = next((h for h in cells if _KEY_HEADER.match(h.upper().strip(" :"))), "")
    key = key or (cells.get(key_header) if key_header else "") or next(iter(cells.values()))
    values = []
    for h, v in cells.items():
        if h == key_header or _PLACEHOLDER_CELL.match(v):
            continue
        hu = h.upper()
        if _MODEL_HEADER.search(hu):
            got = [m.group(0) for m in re.finditer(_MODEL_VALUE, v.upper())] or \
                ([v] if re.search(r"\d", v) and len(v) <= 30 else [])
            values += [{"kind": "model", "value": g, "header": h} for g in dict.fromkeys(got)]
            continue
        if _MAKER_HEADER.search(hu):
            maker = " ".join(dict.fromkeys(v.split()))
            if re.search(r"[A-Za-z]{3,}", maker):
                values.append({"kind": "maker", "value": maker[:60], "header": h})
            continue
        long_cell = len(v) > 80
        for kind, val in _text_values(v):
            if kind == "model" and long_cell:
                continue
            values.append({"kind": kind, "value": val, "header": h, "long": long_cell})
        if not long_cell and len(v) <= 40:
            unit = _UNIT_HEADER.search(hu)
            if unit and re.fullmatch(r"[\d./\s-]+[A-Z]{0,3}", v.upper()) and not any(x["value"] == v for x in values):
                dim = unit.group(0) in ("SIZE", "WIDTH", "HEIGHT", "DEPTH", "LENGTH") or unit.group(0).startswith(("THICK", "DIA"))
                electric = re.search(r"BREAKER|WIRE|CONDUIT|FUSE|DISCONNECT|MOCP|MCA|CIRCUIT", hu)
                values.append({"kind": "dim" if dim and not electric else "rating", "value": v, "header": h})
            values.append({"kind": "cell", "value": v, "header": h})
    title = ctx.get("schedule") or "schedule"
    text = f"{title}: " + " · ".join(f"{h}: {v}" for h, v in cells.items())
    # what names the row: the schedule's title, its key and its first two cells (a panel row that prints the subject
    # only in its second circuit's description is not a row about it)
    head = f"{title}: {key} · " + " · ".join(f"{h}: {v}" for h, v in list(cells.items())[:2])
    return {"kind": "row", "key": str(key)[:80], "where": ", ".join(x for x in (ctx.get("schedule"), ctx.get("sheet")) if x)
            or "this turn's results", "text": text, "head": head, "values": values, "cells": cells,
            "sheet": ctx.get("sheet") or ""}


def _evidence_items(results) -> list[dict]:
    """Every schedule row, record fact and printed passage in this turn's results (an off-subject composite's payload is
    not evidence: only its full-text passages are), in the order the results give them, each once."""
    out, seen = [], set()

    def add(item):
        if not item:
            return
        k = re.sub(r"[^A-Z0-9]", "", item["text"].upper())[:160]
        if k and k not in seen:
            seen.add(k)
            out.append(item)

    def walk(x, ctx, depth=0):
        if depth > 10 or len(out) > 400:
            return
        if isinstance(x, (list, tuple)):
            for v in x:
                walk(v, ctx, depth + 1)
            return
        if not isinstance(x, dict):
            return
        if x.get("off_subject") or (x.get("relevance") or {}).get("level") == "off":
            walk(x.get("text_search"), ctx, depth + 1)
            return
        here = dict(ctx)
        for k in ("schedule", "table_title", "table"):
            if isinstance(x.get(k), str) and x[k].strip():
                here["schedule"] = x[k].strip()
                break
        sheet = x.get("sheet") or x.get("sheet_no") or x.get("schedule_sheet")
        if not sheet and isinstance(x.get("sheets"), list) and x["sheets"] and isinstance(x["sheets"][0], str):
            sheet = x["sheets"][0]
        if not sheet and isinstance(x.get("source"), dict):
            sheet = x["source"].get("sheet")
        if isinstance(sheet, str) and sheet.strip():
            here["sheet"] = sheet.strip()
        sec = x.get("section") or (x.get("number") if x.get("title") and re.match(r"\d{2}\s?\d{2}", str(x.get("number") or ""))
                                   else None)
        if isinstance(sec, str) and sec.strip():
            here["section"] = sec.strip()
        if isinstance(x.get("cells"), dict) and x["cells"]:
            add(_row_item(x["cells"], here, str(x.get("row") or "")))
            return
        if "value" in x and ("qualifier" in x or "topic" in x) and not isinstance(x.get("value"), (dict, list)):
            val = " ".join(str(x.get(k) or "") for k in ("value", "unit")).strip()
            qual = str(x.get("qualifier") or x.get("topic") or "")
            if val and not _UNKNOWN_FACT.search(qual):
                text = f"{qual}: {val}" + (f" ({x['quote']})" if x.get("quote") else "")
                out_v = [{"kind": "rating", "value": val, "header": qual}]
                add({"kind": "fact", "key": qual[:80], "where": here.get("sheet") or "this turn's results", "text": text,
                     "values": out_v, "sheet": here.get("sheet") or ""})
            return
        text = x.get("text")
        if isinstance(text, str) and len(text.strip()) >= 12:
            text = " ".join(text.split())
            if x.get("kind") == "schedule row" and ": " in text:
                title, _, rest = text.partition(": ")
                cells = dict(kv.split(": ", 1) for kv in rest.split(" · ") if ": " in kv)
                add(_row_item(cells, {**here, "schedule": title}))
                return
            where = here.get("sheet") or (f"spec section {here['section']}" if here.get("section") else "") \
                or (x["title"].strip() if isinstance(x.get("title"), str) else "") or "this turn's results"
            label = (f"{x['heading']} " if isinstance(x.get("heading"), str) and x["heading"] else "") + \
                (f"{x['number']}. " if isinstance(x.get("number"), (str, int)) and str(x.get("number")).strip() else "")
            values = [{"kind": k, "value": v, "header": ""} for k, v in _text_values(text)]
            add({"kind": "passage", "key": (str(x.get("code") or x.get("mark") or "") or "")[:40], "where": where,
                 "text": label + text, "values": values, "sheet": here.get("sheet") or ""})
            return
        for k, v in x.items():
            if k == "lines" and isinstance(v, list) and v:
                # a sheet read (read_sheet_text): its printed lines as overlapping passages of three, so a wrapped
                # note is judged whole ("…MAXIMUM 2 PIPES PER / CONDUIT")
                texts = [" ".join(str(ln.get("text") if isinstance(ln, dict) else ln if isinstance(ln, str) else "").split())
                         for ln in v[:400]]
                texts = [t for t in texts if t]
                for i in range(0, len(texts), 2):
                    window = " / ".join(texts[i:i + 3])
                    if len(window) >= 12:
                        add({"kind": "passage", "key": "", "where": here.get("sheet") or "this turn's sheet read",
                             "text": window, "values": [{"kind": kk, "value": vv, "header": ""} for kk, vv in _text_values(window)],
                             "sheet": here.get("sheet") or ""})
                continue
            if k in _OMIT_SKIP or str(k).startswith("_"):
                continue
            walk(v, here, depth + 1)

    for r in results or ():
        walk(_json(r), {})
    return out


def _key_tokens(item: dict) -> list[str]:
    key = str(item.get("key") or "").upper()
    toks = [m.group(0) for m in _KEY_TOKEN.finditer(key)]
    if not toks and item["kind"] == "row":
        toks = [w for w in re.findall(r"[A-Z][A-Z0-9]{2,}", key) if w not in _MAKER_GENERIC][:2]
    return list(dict.fromkeys(toks))


def omission_check(question: str, reply: str, results, *, project_id: str | None = None,
                   limit: int = MAX_OMISSION_ITEMS) -> dict:
    """What this turn's answer-bearing evidence prints that ``reply`` leaves out: {"found", "items" (what was checked,
    with each decision), "omitted": [{label, where, missing, whole}], "skipped", "list", "asked"}. Never raises."""
    out = {"found": False, "items": [], "omitted": [], "skipped": "", "list": False, "asked": []}
    try:
        return _omission_check(question, reply, results, project_id, limit, out)
    except Exception as error:   # noqa: BLE001 - the check never fails the turn
        import logging
        logging.getLogger("spline").warning("omission check failed", exc_info=True)
        return {**out, "found": False, "omitted": [], "skipped": f"error: {type(error).__name__}: {str(error)[:160]}"}


def _omission_check(question, reply, results, project_id, limit, out) -> dict:
    from agent_v2 import record, textsearch
    q = " ".join(str(question or "").split())
    # "bolt spec for steel connections": an estimator's short noun-phrase query is a question too
    asks = _QUESTION_FORM.search(q) or (len(q.split()) <= 20 and not re.search(r"[.!]\s+\S", q))
    if not reply or not q or not asks or _WRITE_ASK.search(q):
        out["skipped"] = "not a question"
        return out
    if reply.rstrip().endswith("?") and len(reply) < 400:
        out["skipped"] = "the reply asks the person a question"
        return out
    subject = record.subject_terms(q, None, project_id)
    if not (subject.get("marks") or subject.get("words") or subject.get("common") or subject.get("refs")):
        out["skipped"] = "the question names no subject"
        return out
    terms = textsearch.compile_terms({**subject, "mark_forms": subject.get("mark_forms") or {}})
    asked_kinds = [k for k, rx in _ASK_KIND if rx.search(q)]
    is_list = bool(_LIST_ASK.search(q)) and not (asked_kinds and not re.search(r"\b(?:what|which)\s+are\b|\blist\b|\ball\b",
                                                                             q, re.I))
    out["list"], out["asked"] = is_list, asked_kinds
    asked_disc = set(subject.get("disciplines") or ())
    # a field the question names that no value kind covers ("mounting", "finish", "color"): the cells under a header
    # that prints it are asked
    fields = [w for w in subject.get("words") or [] if len(w) >= 4 and not any(rx.search(w) for _k, rx in _ASK_KIND)]
    field_rx = [textsearch.word_rx(w) for w in fields] + \
        [re.compile(r"(?<![A-Z])" + re.escape(a) + r"(?![A-Z])", re.I) for w in fields
         for a in (subject.get("aliases") or {}).get(w, ()) if len(a) <= 6]
    cands = []
    for i, item in enumerate(_evidence_items(results)):
        hits = textsearch._hits(item["text"], terms)
        if not hits or not textsearch.qualifies(hits, subject):
            continue
        kinds = {k for k, _t in hits}
        disc = record._prefix_discipline(item.get("sheet")) if item.get("sheet") else ""
        if asked_disc and disc and disc not in asked_disc and disc != "general":
            continue            # another trade's sheet: the relevance gate's discipline rule
        head = textsearch._hits(item["head"], terms) if item.get("head") else hits
        item = {**item, "hits": [t for _k, t in hits], "mark_hit": "mark" in kinds, "common_only": kinds == {"common"},
                "names_it": bool(head) and textsearch.qualifies(head, subject),
                "score": textsearch._score(hits, item["text"], subject) + (2 if item["kind"] in ("row", "fact") else 0),
                "order": i}
        if item["kind"] == "passage" and _BOILERPLATE.search(item["text"]) and not item["mark_hit"] and \
                not (kinds & {"word"} and len([1 for k, _ in hits if k == "word"]) >= max(1, len(subject.get("words") or []))):
            continue            # a general note that only shares a word with the question is boilerplate
        cands.append(item)
    if any(c["kind"] in ("row", "fact") for c in cands):
        cands = [c for c in cands if not (c["kind"] == "passage" and c["common_only"])]
    cands.sort(key=lambda c: (-c["score"], c["order"]))
    items = cands[:limit]
    if not items:
        out["skipped"] = "no answer-bearing evidence in this turn's results"
        return out
    rc = _canon(_prose(reply))
    prose = _prose(reply)
    qmarks = {re.sub(r"[^A-Z0-9]", "", m.upper()) for m in subject.get("marks") or []}
    item_canons = [_canon(c["text"]) for c in items]
    reply_words = set(_content(prose))
    top = items[0]["score"]
    for n, item in enumerate(items):
        toks = _key_tokens(item)
        others = [t for j, it in enumerate(items) if j != n for t in _key_tokens(it)]
        # a key that the question itself names, or that another item shares (the same mark in two schedules), does
        # not show which item the reply covers: its own values must (a list names the member once, which is enough)
        named = any(re.sub(r"[^A-Z0-9]", "", t).startswith(tuple(qmarks)) for t in toks) if qmarks else False
        shared = any(_canon(t) in {_canon(o) for o in others} for t in toks)
        key_said = bool(toks) and not named and (is_list or not shared) and any(_present(t, "key", rc, prose) for t in toks)
        distinct = [v for v in item["values"] if not any(_canon(v["value"]) in c for j, c in enumerate(item_canons) if j != n)
                    and (v["kind"] != "cell" or re.search(r"\d", v["value"]) or len(re.sub(r"\W", "", v["value"])) >= 4)]
        value_said = any(_present(v["value"], v["kind"], rc, prose) for v in distinct)
        words = set(_content(item["text"]))
        overlap = len(words & reply_words) / len(words) if item["kind"] == "passage" and len(words) >= 3 else 0.0
        mentioned = key_said or value_said or overlap >= 0.5
        asked_hdr = [v for v in item["values"] if v.get("header") and any(rx.search(v["header"]) for rx in field_rx)]
        want = set(asked_kinds) or ({"rating"} if item["kind"] == "fact" else
                                    {"model", "maker"} if item["kind"] == "row" and not is_list else set())
        required = [v for v in item["values"] if (v["kind"] in want and not (v.get("long") and item["kind"] == "row"
                                                                              and v["kind"] in ("dim", "rating")))]
        required = list({_canon(v["value"]): v for v in [*asked_hdr, *required]}.values())
        if item["kind"] == "passage":
            required = required[:3]
        missing = [v for v in required if not _present(v["value"], v["kind"], rc, prose)]
        entry = {"key": item["key"] or item["text"][:60], "kind": item["kind"], "where": item["where"],
                 "score": item["score"], "mentioned": mentioned, "gave": len(required) - len(missing)}
        out["items"].append(entry)
        if not mentioned:
            # a property question ("the model of WC-1") needs only the items that print a value of that property
            has_asked = not asked_kinds or is_list or any(v["kind"] in asked_kinds for v in item["values"]) or asked_hdr
            eligible = item["names_it"] and has_asked and (is_list or item["mark_hit"] or (
                not qmarks and subject.get("words") and not item["common_only"] and item["score"] >= top
                and all(w in item["hits"] for w in subject["words"])))
            if eligible:
                entry["decision"] = "omitted"
                out["omitted"].append({**_brief_item(item), "missing": [], "whole": True})
            else:
                entry["decision"] = "not required"
            continue
        if missing:
            entry["decision"] = "values missing"
            entry["missing"] = [v["value"] for v in missing]
            out["omitted"].append({**_brief_item(item), "missing": missing[:OMISSION_VALUES], "whole": False})
        else:
            entry["decision"] = "covered"
        if item["kind"] in ("passage", "fact") and item["score"] >= top and not is_list:
            # the note the reply draws on: each requirement clause it prints that the reply leaves out ("solid
            # blocking … spanning at least two studs" behind "strap the heater to the wall")
            gone = _clauses_missing(item["text"], reply_words)
            if gone:
                entry["decision"] = "clauses missing"
                entry["missing"] = gone
                out["omitted"].append({**_brief_item(item), "whole": False,
                                       "missing": [{"kind": "clause", "value": c, "header": ""} for c in gone]})
    if not is_list and asked_kinds and out["omitted"]:
        best = [e for e, it in zip(out["items"], items) if it["score"] >= top]
        # one value asked: a reply that gives a value of that kind from the best item answers it
        if any(e.get("decision") == "covered" or (e.get("mentioned") and e.get("gave")) for e in best):
            out["skipped"] = "the question asks for one value and the reply gives it"
            out["omitted"] = [o for o in out["omitted"] if o.get("missing") and all(m["kind"] == "clause" for m in o["missing"])]
            for e in out["items"]:
                if e.get("decision") in ("omitted", "values missing"):
                    e["decision"] = "skipped (single value answered)"
    out["found"] = bool(out["omitted"])
    out["considered"] = len(cands)
    return out


_REQUIREMENT = re.compile(r"\b(?:SHALL|MUST|PROVIDE[DS]?|INSTALL(?:ED)?|MIN(?:IMUM)?\.?|MAX(?:IMUM)?\.?|AT\s+LEAST|NOT\s+(?:LESS|MORE|"
                          r"EXCEED)|REQUIRED|EACH|BOTH|SPANNING|O\.?\s?C\.?)\b|\d", re.I)
MAX_CLAUSES = 3


def _clauses_missing(text: str, reply_words: set) -> list[str]:
    """The requirement clauses of a printed passage that the reply leaves out: a clause (sentence or ;-part, wrapped
    lines joined) with a requirement word or a number and at least four content words, under a third of which the
    reply uses. At most MAX_CLAUSES, in print order."""
    flat = re.sub(r"\s+/\s+", " ", " ".join(str(text or "").split()))
    flat = re.sub(r"^[^:]{0,80}:\s+(?=\S)", "", flat) if re.match(r"^[A-Z][A-Z0-9 ,.&'/()-]{2,80}:\s", flat) else flat
    out = []
    pieces = []
    for cl in re.split(r"(?<=[.;])\s+(?=[A-Z0-9(])|(?<=\.)\s*(?=\(?[A-Z0-9]{1,2}[.)]\s)", flat):
        # a requirement listed after a comma is its own clause ("…FOR EVERY POKE-THRU DEVICE, MAXIMUM 2 PIPES PER
        # CONDUIT, ROUTE TO ACCESSIBLE CEILING")
        pieces += [x for x in re.split(r",\s+(?=[A-Z])", cl) if x.strip()]
    for cl in pieces:
        cl = cl.strip(" ;,")
        words = set(_content(cl))
        if len(words) < (3 if re.search(r"\d", cl) else 4) or not _REQUIREMENT.search(cl):
            continue
        if len(words & reply_words) / len(words) <= 0.34:
            out.append(_short(cl, 200))
        if len(out) >= MAX_CLAUSES:
            break
    return out


def _brief_item(item: dict) -> dict:
    """An evidence item as named in the note: its key (mark / row / passage start), where it is printed, and up to
    OMISSION_VALUES of its values (or its text)."""
    if item["kind"] == "row":
        vals = [f"{h} {v}" for h, v in item["cells"].items() if _canon(v) != _canon(item["key"]) and not _PLACEHOLDER_CELL.match(v)]
        label = item["key"] or "row"
        body = "; ".join(_short(v, 90) for v in vals[:OMISSION_VALUES])
    elif item["kind"] == "fact":
        label, body = item["key"], item["values"][0]["value"]
    else:
        label, body = item["key"] or "", f"\"{_short(item['text'], 200)}\""
    return {"label": label, "where": item["where"], "body": body, "kind": item["kind"]}


def _omission_lines(found: list[dict], chars: int) -> list[str]:
    lines, used = [], 0
    for o in found:
        if o["whole"]:
            line = (f"{o['label']} — " if o["label"] else "") + f"{o['where']}: {o['body']}"
        else:
            line = f"{o['label']} ({o['where']}): " + "; ".join(
                (f"{v['header']} " if v.get("header") and v["kind"] != "rating" or (v.get("header") and o["kind"] == "row")
                 else "") + v["value"] for v in o["missing"])
        line = _short(line, 300)
        if used + len(line) > chars and lines:
            lines.append(f"(and {len(found) - len(lines)} more)")
            break
        lines.append(line)
        used += len(line)
    return lines


def omission_note(res: dict, also: bool = False) -> str:
    """The repair note: each omitted item with its source; include them, drop unrelated text, add nothing else."""
    lines = _omission_lines(res["omitted"], OMISSION_NOTE_CHARS)
    head = "Also, your" if also else "[OpenTakeoff] Before this is shown: your"
    return (head + " answer leaves out what this turn's results print for the question — " + " | ".join(lines)
            + ". Include each of these in the answer with its source (sheet, schedule or section), from these results "
            "only: never add a fact they do not print. Drop text that does not answer the question; keep everything else "
            "that does. The person has not seen that draft: write the answer again as if for the first time (no mention "
            "of a correction). Call a tool only if you need a result you do not have.")


def omission_append(res: dict) -> str:
    """The line added in code when the retry still leaves them out: the omitted items with their sources, nothing else —
    only statements with a sheet (never a two-word scrap of "this turn's results" such as "CLEANOUT TO GRADE")."""
    keep = [o for o in res["omitted"] if _substantial(o)]
    if not keep:
        return ""
    return "Also printed:\n" + "\n".join(f"- {line}" for line in _omission_lines(keep, 900))


def _substantial(o: dict) -> bool:
    if o.get("where") in (None, "", "this turn's results"):
        return False
    if re.match(r"\s*[\[{(]['\"]?\w+['\"]?\s*:", f"{o.get('where')} {o.get('body') or ''}") or "'bbox'" in str(o.get("body") or ""):
        return False        # a tool's raw object, never a statement of the set
    if not o.get("whole"):
        return bool(o.get("missing"))
    body = str(o.get("body") or "")
    return len(set(_content(body))) >= 5 or bool(re.search(r"\d", body))


def omission_event(res: dict, **extra) -> dict:
    """The per-turn record of the omission check (log line and trace event)."""
    return {"omitted": len(res.get("omitted") or []), "list": res.get("list"), "asked": res.get("asked"),
            "considered": res.get("considered", 0), "skipped": res.get("skipped") or "",
            "checked": [{k: e.get(k) for k in ("key", "kind", "where", "decision", "missing")} for e in res.get("items") or []],
            **extra}


# ── quotes: a phrase the reply quotes as printed that no indexed text prints (2026-10-28) ───────────────────────────
# Round 7 grading: replies quoted words the set never prints ("one sheet prints 'SHEET METAL ROOFING'") and built a
# conflict on them. A quote presented as the set's words (in capitals, or after "reads / prints / says / notes / labeled"
# or a sheet number) is looked up, spaces and line breaks ignored, in this turn's results and the project's indexed text
# (every page line, specification clause and record entry). One repair round names the quotes not found; a quote still
# not found afterwards is kept and labelled as not found verbatim in code (nothing is deleted).
MAX_QUOTES = 8
QUOTE_MIN_CHARS = 10
QUOTE_RUN_SHARE = 0.6        # of a quote's three-word runs printed somewhere: a misreading, not an invention
_QUOTE_RX = re.compile(r"[\"“]([^\"”\n]{6,240})[\"”]")
_QUOTE_LEAD = re.compile(r"(?:\b(?:reads?|reading|prints?|printed|says?|said|states?|stated|notes?|noted|labell?ed|"
                         r"calls?\s+(?:it\s+)?out|called\s+out|titled|headed|marked|shows?|lists?|specif(?:y|ies))\b"
                         r"|[:—–]\s*\*{0,2}\s*$)[^\"“\n]{0,40}$", re.I)
_CORPUS: dict = {}


def _glued(text: str) -> str:
    return re.sub(r"[^A-Z0-9]", "", str(text or "").upper().replace("’", "'"))


def _project_corpus(project_id: str | None, project_dir=None) -> str:
    """Every indexed text of the project, glued (uppercase letters and digits only), cached by the index files' times."""
    if not project_id and not project_dir:
        return ""
    import store
    from project_record import inputs
    d = Path(project_dir) if project_dir else store.PROJECTS_DIR / str(project_id)
    try:
        stamp = max((p.stat().st_mtime for p in (d / "index").glob("*") if p.is_file()), default=0.0)
    except OSError:
        stamp = 0.0
    hit = _CORPUS.get(str(d))
    if hit and hit[0] == stamp:
        return hit[1]
    parts = []      # one printed line each (with the line it continues on), never two unrelated texts run together
    try:
        proj = inputs.project(d)
        for fobj in proj.get("source_files") or []:
            for pg in inputs.pages(d, fobj.get("sha256") or "") or []:
                lines = [ln for ln in pg.get("lines") or [] if ln]
                for ln in lines:
                    parts.append(str(ln[0]))
                    nxt = ln[2] if len(ln) > 2 and isinstance(ln[2], int) else -1
                    if 0 <= nxt < len(lines):
                        parts.append(f"{ln[0]} {lines[nxt][0]}")
        books, _p, _s = inputs.spec_books(d, proj)
        for b in books:
            parts.extend(str(c.get("text") or "") for c in b.get("clauses") or [])
        from project_record import storage
        rec = storage.load(d) or {}
        for part in (rec.get("parts") or {}).values():
            for e in ((part or {}).get("entities") or {}).values() if isinstance((part or {}).get("entities"), dict) else ():
                vals = []
                _strings(e.get("facts") or {}, vals)
                parts.extend(vals)
    except Exception:   # noqa: BLE001 - an unreadable index checks nothing
        return ""
    glued = "|".join(_glued(x) for x in parts)
    if len(_CORPUS) > 16:
        _CORPUS.clear()
    _CORPUS[str(d)] = (stamp, glued)
    return glued


def _strings(x, out, depth=0):
    if depth > 10 or len(out) > 4000:
        return
    if isinstance(x, str):
        out.append(x)
    elif isinstance(x, dict):
        for v in x.values():
            _strings(v, out, depth + 1)
    elif isinstance(x, (list, tuple)):
        for v in x:
            _strings(v, out, depth + 1)


def quote_check(reply: str, project_id: str | None, results=(), *, question: str = "", project_dir=None) -> list[dict]:
    """[{quote, span, missing: [segments]}]: quotes presented as the set's words that neither this turn's results nor the
    project's indexed text print (ellipses split a quote into segments, each looked up)."""
    if not reply:
        return []
    texts = []
    _strings(list(results or ()), texts)
    turn = _glued(" ".join(texts))
    asked = _glued(question)
    corpus = None
    out = []
    for m in _QUOTE_RX.finditer(reply):
        q = m.group(1)
        letters = re.sub(r"[^A-Za-z]", "", q)
        caps = bool(letters) and sum(c.isupper() for c in letters) >= 0.7 * len(letters)
        lead = reply[max(0, m.start() - 60):m.start()]
        if not (caps or _QUOTE_LEAD.search(lead) or re.search(r"[A-Z]{1,3}-?\d{1,3}(?:\.\d{1,2})?[A-Z]?[^\w\n]{0,6}$", lead)):
            continue        # a scare quote or the person's own words, not a citation of the set
        if re.match(r"\d", reply[m.start() - 1:m.start()]) or re.search(r"\d$", q.rstrip()) and \
                not re.search(r"\d\s*$", reply[m.end():m.end() + 1]):
            continue        # an inch mark (6'-0", 4" C.O.), not a quotation
        missing = []
        body = re.sub(r"[*_`]", "", q)
        # an ellipsis, a table's " · " and a line join " / " separate pieces printed apart
        for seg in re.split(r"\s*(?:…|\.\.\.|\[\.\.\.\]|\s·\s|\s/\s|;\s)\s*", body):
            g = _glued(seg)
            if len(g) < QUOTE_MIN_CHARS or g in turn or (asked and g in asked):
                continue
            if corpus is None:
                corpus = _project_corpus(project_id, project_dir)
            if not corpus or g in corpus:
                continue
            # a small misreading ("S." for "5.") or a dropped word: most of its three-word runs are printed
            words = [w for w in re.findall(r"[A-Za-z0-9]+", seg)]
            runs = [_glued(" ".join(words[i:i + 3])) for i in range(max(1, len(words) - 2))]
            runs = [r for r in runs if len(r) >= 6]
            if runs and sum(r in corpus or r in turn for r in runs) >= QUOTE_RUN_SHARE * len(runs):
                continue
            missing.append(seg.strip())
        if missing:
            out.append({"quote": q, "span": (m.start(), m.end()), "missing": missing})
        if len(out) >= MAX_QUOTES:
            break
    return out


def quote_note(found: list[dict]) -> str:
    items = " | ".join(f"\"{_short(s, 160)}\"" for f in found for s in f["missing"])
    return ("[OpenTakeoff] Before this is shown: your answer quotes words no indexed text of this project prints — "
            + items + ". Quote only text this turn's results print, exactly; otherwise say it in your own words without "
            "quotation marks and without attributing it to a sheet, and drop any conclusion (a conflict, an absence) "
            "resting on it. The person has not seen that draft: write the answer again as if for the first time (no "
            "mention of a correction).")


QUOTE_LABEL = " _(not found verbatim in the indexed text)_"


def quote_mark(reply: str, found: list[dict]) -> str:
    """Each quote still not found, kept, with a label after it (found by its text: other edits may have moved it; a quote
    an edit replaced is gone and needs none)."""
    text = reply
    for f in found:
        for m in reversed(list(re.finditer(r"[\"“]" + re.escape(f["quote"]) + r"[\"”]", text))):
            if not text.startswith(QUOTE_LABEL, m.end()):
                text = text[:m.end()] + QUOTE_LABEL + text[m.end():]
    return text

