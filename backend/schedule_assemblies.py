"""Which company assembly prices a schedule row: the reverse of "make conditions from my assemblies".

The Library already turns assemblies into conditions (condition_library.from_assemblies). A drawing schedule runs the
other way: its rows become conditions (the Scope panel's "Add to conditions?"), and each needs the assembly that prices
it. That choice is read off the row's own words (its type / description / model columns), never its tag: P-1 is a water
closet on one job and a lavatory on the next.

* a mapping the company saved wins: an estimator picked an assembly for a row that read "WATER CLOSET, FLOOR MOUNTED,
  FLUSH VALVE" in plumbing, so every later row in plumbing that reads that way gets it. Stored in the Library
  (``WORKSPACE/library/schedule_maps.json``) beside the conditions and assemblies, one entry per trade + words.
* else the company assembly in the row's trade whose name shares the most words with the row, when it shares a real one.
* else none: the condition is made unpriced and says so; nothing is guessed across trades.

Stored entries hold an assembly id and the words, never a price.
"""
from __future__ import annotations

import re
import time

import company_library as lib
from collab.workspace import Lock

_LOCK = Lock("schedule_maps")
# columns that say what a row is (in the order a person reads them), never its size, rating or location
WHAT_COLUMNS = re.compile(r"^(?:DESCRIPTION|DESCR\.?|TYPE|FIXTURE|ITEM|EQUIPMENT(?:\s+DESCRIPTION)?|UNIT\s+TYPE|"
                          r"SERVICE|NAME|PRODUCT|MATERIAL|FINISH|STYLE|FUNCTION|DEVICE|SYSTEM)\b", re.I)
STOP = {"AND", "OR", "THE", "WITH", "FOR", "OF", "TO", "IN", "ON", "AT", "BY", "AS", "SEE", "PER", "TYP", "TYPICAL",
        "NOTE", "NOTES", "REFER", "PLANS", "SPEC", "SPECS", "EQUAL", "APPROVED", "MANUFACTURER", "MODEL", "NO", "SIM",
        "ASSEMBLY", "EA", "EACH", "UNIT", "UNITS", "NEW", "EXISTING", "SCHEDULE", "LIST", "TABLE", "DATA"}
TITLE_TAIL = re.compile(r"\s*\b(?:SCHEDULES?|LIST|TABLE|DATA)\b.*$", re.I)


def _path():
    return lib.root() / "schedule_maps.json"


def words(text) -> list[str]:
    out = []
    for w in re.findall(r"[A-Z][A-Z]+", str(text or "").upper()):
        w = w[:-1] if len(w) > 4 and w.endswith("S") and not w.endswith("SS") else w     # CLOSETS -> CLOSET
        if w not in STOP and w not in out:
            out.append(w)
    return out


def title_noun(title) -> str:
    """"ELECTRIC HEATING COIL SCHEDULE" -> "Electric heating coil": what every row of an equipment schedule is."""
    # "FINISH LEGEND (BASIS OF DESIGN, SEE SPECIFICATIONS…)" -> "Finish legend": a title's aside says nothing a row is
    t = TITLE_TAIL.sub("", re.sub(r"\s*\([^)]*\)?", " ", str(title or ""))).strip(" -:·")
    return t[:1].upper() + t[1:].lower() if t else ""


def row_text(headers, cells, key="", title="") -> str:
    """The words that say what a row is: its type / description columns. An equipment schedule often has none (tag,
    served by, maker, model): the schedule's title says what each row is, then its other cells."""
    cells = cells or {}
    picked = [str(cells.get(h) or "") for h in headers or [] if WHAT_COLUMNS.match(str(h).strip())]
    noun = title_noun(title)
    if not any(picked):
        picked = [str(v or "") for h, v in cells.items() if str(v or "").strip() != str(key or "").strip()][:4]
        if noun:
            picked = [noun, "·", *picked]
    elif noun and len(words(" ".join(picked))) < 3 and not set(words(noun)) & set(words(" ".join(picked))):
        picked = [noun, "·", *picked]     # TYPE "AIR COOLED" alone could be a chiller: the title says heat pump
    return " ".join(p for p in picked if p).strip()[:240]


def load() -> list[dict]:
    data = lib._read_json(_path(), {})
    rows = data.get("maps") if isinstance(data, dict) else None
    return [r for r in rows or [] if isinstance(r, dict) and r.get("assembly_id") and r.get("words")]


def remember(trade: str, text: str, assembly_id: str, assembly_name: str = "", by: str = "") -> dict:
    """Save "rows reading like this, in this trade, are priced with that assembly"; a later save for the same words wins."""
    w = words(text)
    if not w or not str(assembly_id or "").strip():
        raise lib.LibraryError("a row's words and an assembly are both needed")
    trade = str(trade or "").strip().lower()
    entry = {"trade": trade, "words": w[:12], "text": str(text or "")[:240], "assembly_id": str(assembly_id)[:80],
             "assembly_name": str(assembly_name or "")[:120], "by": str(by or "")[:80], "ts": int(time.time())}
    with _LOCK:
        rows = [r for r in load() if not (r.get("trade") == trade and r.get("words") == entry["words"])]
        rows.append(entry)
        lib._write_json(_path(), {"version": 1, "maps": rows[-2000:]})
    return entry


def forget(trade: str, text: str) -> bool:
    w = words(text)[:12]
    trade = str(trade or "").strip().lower()
    with _LOCK:
        rows = load()
        keep = [r for r in rows if not (r.get("trade") == trade and r.get("words") == w)]
        if len(keep) != len(rows):
            lib._write_json(_path(), {"version": 1, "maps": keep})
            return True
    return False


def _overlap(a: list[str], b: list[str]) -> float:
    if not a or not b:
        return 0.0
    hit = len(set(a) & set(b))
    return hit / max(len(set(b)), 1)


TAG_IN_NAME = re.compile(r"\b([A-Z]{1,4}-?\d{1,3}[A-Z]?)\b")


def _tags_in(name) -> set[str]:
    return {t.replace("-", "") for t in TAG_IN_NAME.findall(str(name or "").upper())}


def _fit(row_words: list[str], name, key="", row_text="") -> tuple[float, int] | None:
    """How well a library name fits a row: (share of the name's words the row says, words shared), or None. One shared
    word is not a match ("FLOOR" alone priced a rooftop unit as a water closet), nor is half the name ("EDGE-LIT LED"
    priced a 4' linear S3 as a 2x4 troffer). A name that carries another row's tag ("... R1 troffer") is that row's."""
    # a tag-shaped word the row itself says (IP65, CAT6, T8) is a spec the two share, not another row's tag
    tags, k = _tags_in(name) - _tags_in(row_text), str(key or "").upper().replace("-", "").replace(" ", "")
    if tags and k and k not in tags:
        return None
    nw = [x for x in words(name) if len(x) >= 3]
    shared = [x for x in nw if x in row_words]
    if k and k in tags and shared:
        return (2.0, len(shared))      # named for this very tag, and about the same thing (P-1 is a WC and a luminaire)
    if not nw or len(shared) < min(2, len(nw)) or len(shared) / len(nw) <= 0.5:
        return None
    return (len(shared) / len(nw), len(shared))


def suggest(trade: str, text: str, assemblies: list[dict], maps: list[dict] | None = None, key: str = "") -> dict | None:
    """{assembly_id, assembly_name, how: "saved" | "name", why} for one row, or None."""
    w = words(text)
    if not w:
        return None
    trade = str(trade or "").strip().lower()
    have = {a.get("id"): a for a in assemblies or [] if a.get("id") and (a.get("components") or [])}
    best, score = None, 0.0
    for m in maps if maps is not None else load():
        if m.get("trade") != trade or m.get("assembly_id") not in have:
            continue
        s = _overlap(w, m["words"])
        if s > score and s >= 0.75:
            best, score = m, s
    if best:
        a = have[best["assembly_id"]]
        return {"assembly_id": a["id"], "assembly_name": a.get("name") or best.get("assembly_name") or "", "how": "saved",
                "why": f"saved for rows reading “{best.get('text') or ' '.join(best['words'])}”"}
    cand, top = None, None
    for a in have.values():
        at = str(a.get("trade") or "").strip().lower()
        if at and trade and at != trade and not (trade in at or at in trade):
            continue
        f = _fit(w, a.get("name"), key, text)
        if f and (top is None or f > top):
            cand, top = a, f
    if cand:
        return {"assembly_id": cand["id"], "assembly_name": cand.get("name") or "", "how": "name",
                "why": "its name matches the row: " + ", ".join(x.lower() for x in words(cand.get("name")) if x in w)}
    return None


def price_item(trade: str, text: str, items, key: str = "") -> dict | None:
    """No assembly fits: the company's price-list item (each, in the row's trade) whose name shares the most words with
    the row. It prices the condition the way "Price with" a list item does (lib/assemblies.js listAssembly)."""
    w = words(text)
    trade = str(trade or "").strip().lower()
    if isinstance(items, dict):   # costbook.load()["items"] is keyed by id
        items = [{"id": k, **v} for k, v in items.items() if isinstance(v, dict)]
    best, top = None, None
    for it in items or []:
        if not isinstance(it, dict):
            continue
        if it.get("category") == "labor" or str(it.get("unit") or "").strip().lower() not in ("ea", "each"):
            continue
        it_trade = str(it.get("trade") or "").strip().lower()
        if it_trade and trade and it_trade != trade and not (trade in it_trade or it_trade in trade):
            continue
        f = _fit(w, it.get("name"), key, text)
        if f and (top is None or f > top):
            best, top = it, f
    if best is None:
        return None
    return {"item_id": best["id"], "item_name": best.get("name") or "", "how": "price list",
            "why": "price-list item matching the row: " + ", ".join(x.lower() for x in words(best.get("name")) if x in w)}


def _norm_code(c) -> str:
    return re.sub(r"[\s\-._]+", "", str(c or "").upper())


_CODE = re.compile(r"^[A-Z]{1,6}\d{0,4}[A-Z]?$")
_NAME_CODE = re.compile(r"^[A-Z]{1,6}(?:[-.]?\d{1,4}[A-Z]?)?$")
_UNIT_FAMILY = {"sf": "area", "sy": "area", "sq": "area", "m2": "area", "lf": "linear", "m": "linear", "ea": "count",
                "each": "count", "cy": "volume", "cf": "volume", "m3": "volume"}


def code_of(x: dict) -> str:
    """The code a Library item or assembly goes by: its code, else a name that is only a code printed in capitals
    ("LVT-1", "GWB"), never a word ("Carpet"). frontend lib/libraryCodePrice.js codeOf."""
    code = str(x.get("code") or "").strip()
    if code and _CODE.match(_norm_code(code)):
        return code
    name = str(x.get("name") or "").strip()
    return name if _NAME_CODE.match(name) else ""


def code_candidates(code: str, items, assemblies: list[dict] | None = None) -> tuple[list[dict], str]:
    """The Library's candidates for a finish code: ([{kind, x, code}], how). Its own code (LVT-1 and LVT-1) when anything
    goes by it, else its tag family whose number does not differ (proposal_export.same_finish, as the legend words: LVT
    and LVP are luxury vinyl; LVT-1 and LVP-2 never). Material only: a labor item is never a candidate."""
    from proposal_export import same_finish
    k = _norm_code(code)
    if not k or not _CODE.match(k):
        return [], ""
    if isinstance(items, dict):
        items = [{"id": i, **v} for i, v in items.items() if isinstance(v, dict)]
    pool = [{"kind": "assembly", "x": a} for a in assemblies or [] if isinstance(a, dict) and a.get("id") and a.get("components")]
    pool += [{"kind": "item", "x": it} for it in items or [] if isinstance(it, dict) and it.get("id") and it.get("category") != "labor"]
    pool = [{**c, "code": cc} for c in pool if (cc := code_of(c["x"]))]
    exact = [c for c in pool if _norm_code(c["code"]) == k]
    if exact:
        return exact, "code"
    return [c for c in pool if same_finish(code, c["code"])], "family"


def _hit(c: dict, code: str, how: str) -> dict:
    x = c["x"]
    if c["kind"] == "assembly":
        return {"assembly_id": x["id"], "assembly_name": x.get("name") or "", "code": c["code"], "measure_kind": x.get("measure_kind") or "",
                "how": "name", "match": how, "why": f"named {c['code']}" if how == "code" else f"the one {c['code']} for {code}"}
    unit = str(x.get("unit") or "").strip().lower()
    return {"item_id": x["id"], "item_name": x.get("name") or "", "code": c["code"], "unit": unit, "unit_cost": x.get("unit_cost"),
            "measure_kind": _UNIT_FAMILY.get(unit, ""), "how": "price list", "match": how,
            "why": f"your price-list item {c['code']}" if how == "code" else f"your one price-list item {c['code']} for {code}"}


def code_item(code: str, items, assemblies: list[dict] | None = None) -> dict | None:
    """A finish code (LVT, CPT-1) priced by the one assembly or price-list item the company coded for it, or for its tag
    family (code_candidates). Several candidates are no price: code_offer lists them. The Yes that makes the condition
    checks the unit against the code's column (lib/libraryCodePrice.js libraryCodeMatch), so an item sold by the EA does
    not price an area."""
    found, how = code_candidates(code, items, assemblies)
    return _hit(found[0], code, how) if len(found) == 1 else None


def code_offer(code: str, items, assemblies: list[dict] | None = None) -> list[dict]:
    """The candidates of a finish code the Library has several of (CPT for CPT-1 and CPT-10): offered, never guessed."""
    found, how = code_candidates(code, items, assemblies)
    return [_hit(c, code, how) for c in found] if len(found) > 1 else []


# columns that say which size a row is (a schedule's FCU-1 … FCU-4 are four sizes of one unit)
SIZE_COLS = re.compile(r"MODEL|\bMBH\b|\bBTU|\bCFM\b|\bTONS?\b|\bSIZE\b|CAPACITY|\bKW\b|\bHP\b|\bGPM\b|\bWATTS?\b|"
                       r"\bGAL|LUMENS?|\bVA\b|\bAMPS?\b", re.I)


def sized_name(item, size) -> str:
    """The material line a per-size row carries (lib/assemblies.js perSizeAssembly names it the same)."""
    return f"{item} \u2013 {size}"[:200]


def _nkey(s) -> str:
    return " ".join(str(s or "").lower().split())


def _material_names(a: dict, assemblies: list[dict], items: list[dict]) -> list[str]:
    if a.get("assembly_id"):
        asm = next((x for x in assemblies or [] if x.get("id") == a["assembly_id"]), None) or {}
        return [str(c.get("item") or "") for c in asm.get("components") or []
                if not (c.get("role") == "labor" or c.get("cost_category") == "labor" or c.get("productivity_ref"))]
    return [str(a.get("item_name") or "")] if a.get("item_id") else []


def _per_size(table: dict, assemblies: list[dict] | None = None, items: list[dict] | None = None) -> None:
    """Rows of one schedule that got the same assembly or price-list item by its name, but differ in size (model,
    capacity, CFM …): its labor fits each, its material price does not — each row's material is priced per size.
    A pairing the estimator saved for the row ("saved") is theirs and stays whole. In place: assembly["per_size"]."""
    groups: dict[str, list[dict]] = {}
    for r in table.get("rows") or []:
        a = r.get("assembly") or {}
        ref = a.get("assembly_id") or a.get("item_id")
        if ref and a.get("how") != "saved":
            groups.setdefault(ref, []).append(r)
    cols = [h for h in table.get("headers") or [] if SIZE_COLS.search(str(h))]
    cols.sort(key=lambda h: 0 if re.search("MODEL", str(h), re.I) else 1)
    for rows in groups.values():
        if len(rows) < 2:
            continue
        differ = [h for h in cols if len({str((r.get("cells") or {}).get(h) or "").strip().upper() for r in rows}) > 1]
        if not differ:
            continue
        for r in rows:
            cells = r.get("cells") or {}
            label = " · ".join(str(cells.get(h)).strip() + ("" if re.search("MODEL", str(h), re.I) else " " + str(h).split()[-1].upper())
                               for h in differ[:2] if str(cells.get(h) or "").strip() not in ("", "-"))
            size = label or str(r.get("key") or "")
            r["assembly"] = {**r["assembly"], "per_size": size}
            # a size priced once (its line's price typed on an estimate is saved to the Library under this name) prices
            # itself on every later job
            mats = [n for n in _material_names(r["assembly"], assemblies or [], items or []) if n]
            have = {_nkey(i.get("name")) for i in items or [] if isinstance(i, dict) and i.get("category") != "labor"}
            if mats and all(_nkey(sized_name(n, size)) in have for n in mats):
                r["assembly"]["per_size_priced"] = True


DIM_COLS = re.compile(r"WIDTH|HEIGHT|\bSIZE\b|LENGTH|DEPTH|THICK", re.I)


# a window row's type, as its schedule names it ("SLIDER", "FIXED", "B")
WINDOW_TYPE = re.compile(r"^(?:(?:WINDOW|UNIT)\s+)?(?:TYPE|OPERATION|STYLE)\b", re.I)


def _window_words(g: dict, r: dict) -> str:
    """A window row's words, short and its own: "Window 3 · SLIDER · 4'-0" × 3'-0"" — the mark, the type and the size.
    Stress test 2026-12-15: every window line on the estimate carried the same long words (the schedule's title, its
    material, finish and glazing columns, alike on every row), the size cut off past them. "" when the row gives neither
    a type nor a size (the row's words then stand)."""
    cells = r.get("cells") or {}
    typ = next((str(cells.get(h) or "").strip() for h in g.get("headers") or []
                if WINDOW_TYPE.match(str(h).strip()) and str(cells.get(h) or "").strip() not in ("", "-", "--")), "")
    if len(typ) > 24:
        typ = " ".join(typ.split()[:3])[:24]
    filled = [(h, str(cells.get(h) or "").strip()) for h in g.get("headers") or []]
    filled = [(str(h), v) for h, v in filled if v not in ("", "-", "--")]
    skip = re.compile(r"HEAD|SILL|MOUNT|A\.?F\.?F|ELEV|ROUGH|\bR\.?O\b", re.I)
    dims = [v for h, v in filled if re.search(r"WIDTH|HEIGHT", h, re.I) and not skip.search(h)]
    size = " × ".join(dims[:2]) or next((v for h, v in filled if re.search(r"\bSIZE\b", h, re.I) and not skip.search(h)), "")
    if not typ and not size:
        return ""
    mark = str(r.get("key") or "").strip()
    return " · ".join(p for p in (f"Window {mark}".strip(), typ, size) if p)[:80]


def describe(trades: list[dict]) -> None:
    """Each schedule row's words for the condition Yes makes (schedule_row.text): what it is, its size and its capacity,
    "Door · A · 3' - 0" × 6' - 8"", "Heat pump · AIR COOLED · 36 MBH". Read off the row alone; nothing is matched or priced
    (scope_tables output, in place). A room finish schedule's codes (PT-1, C-1) take their words from the legend row of
    the same code, when the set has one: ``code_what`` on that table."""
    legend: dict[str, str] = {}
    for v in trades:
        for g in v.get("tables") or []:
            if not g.get("items"):
                continue
            noun = title_noun(g.get("title"))
            for r in g.get("rows") or []:
                if r.get("codes"):
                    continue
                cells = r.get("cells") or {}
                text = row_text(g.get("headers"), cells, r.get("key"), g.get("title"))
                full = text if not noun or noun.lower() in text.lower() else f"{noun} · {text}" if text else noun
                used = lambda h: str(cells.get(h) or "").strip() not in ("", "-", "--") and str(cells.get(h)).strip() not in full
                # width × height (× depth) read as one size; a SIZE cell or a capacity (MBH, CFM, GPM, HP) is its own part
                dims = [str(cells.get(h)).strip() for h in g.get("headers") or []
                        if re.search(r"WIDTH|HEIGHT|LENGTH|DEPTH|THICK", str(h), re.I) and not re.search(r"HEAD|SILL|MOUNT|A\.?F\.?F|ELEV", str(h), re.I)
                        and used(h)]
                extra = [str(cells.get(h)).strip() for h in g.get("headers") or []
                         if SIZE_COLS.search(str(h)) and not re.search(r"MODEL|WIDTH|HEIGHT|LENGTH|DEPTH|THICK", str(h), re.I)
                         and not re.search(r"HEAD|SILL|MOUNT|A\.?F\.?F|ELEV", str(h), re.I) and used(h)][:3]
                parts = [p for p in (full, " × ".join(dims), *extra) if p]
                short = _window_words(g, r) if g.get("kind") == "window" else ""
                if short:
                    r["what"] = short
                elif parts:
                    r["what"] = " · ".join(dict.fromkeys(parts))[:240]
                    legend.setdefault(re.sub(r"[^A-Z0-9]", "", str(r.get("key") or "").upper()), r["what"])
    # a code takes the legend row of its own code, else of the one finish of its tag family (the schedule tags it LVT,
    # the legend prints LUXURY VINYL PLANK under LVP: QA 2026-12-15, the condition had no words and printed "luxury vinyl
    # tile"); several that differ, or none: the code keeps no words (proposal_export.legend_words)
    from proposal_export import legend_words
    for v in trades:
        for g in v.get("tables") or []:
            codes = {c for r in g.get("rows") or [] for c in r.get("codes") or []}
            got = {c: w for c in sorted(codes) if (w := legend_words(c, legend)[0])}
            if got:
                g["code_what"] = got


def annotate_codes(trades: list[dict], assemblies: list[dict], items=None) -> None:
    """A room finish schedule's codes, each priced by the Library item or assembly coded for it (code_item): code_prices,
    and code_offers for a code the Library has several candidates for. By code alone, never by words, so it is on
    whether or not the word suggestions are (main.schedule_pricing_on): QA 2026-12-15, LVT and CPT came unpriced with
    LVT-1 and CPT-1 in the Library."""
    if isinstance(items, dict):   # costbook.load()["items"] is keyed by id
        items = [{"id": k, **v} for k, v in items.items() if isinstance(v, dict)]
    for v in trades:
        for g in v.get("tables") or []:
            if not g.get("items"):
                continue
            codes = {c for r in g.get("rows") or [] for c in r.get("codes") or []}
            if not codes:
                continue
            g["code_prices"] = {c: hit for c in sorted(codes) if (hit := code_item(c, items or [], assemblies))}
            offers = {c: o for c in sorted(codes) if (o := code_offer(c, items or [], assemblies))}
            if offers:
                g["code_offers"] = offers


def annotate(trades: list[dict], assemblies: list[dict], items: list[dict] | None = None) -> None:
    """Each counted schedule row's suggested assembly, else price-list item (scope_tables output, in place); a room
    finish schedule's codes by annotate_codes."""
    maps = load()
    if isinstance(items, dict):   # costbook.load()["items"] is keyed by id
        items = [{"id": k, **v} for k, v in items.items() if isinstance(v, dict)]
    annotate_codes(trades, assemblies, items)
    for v in trades:
        for g in v.get("tables") or []:
            if not g.get("items"):
                continue
            for r in g.get("rows") or []:
                if r.get("codes"):
                    continue
                text = row_text(g.get("headers"), r.get("cells"), r.get("key"), g.get("title"))
                r["what"] = r.get("what") or text      # describe's words (a window's "Window 3 · SLIDER · 4'-0" × 3'-0"") stand
                noun = title_noun(g.get("title"))
                full = text if not noun or noun in text else f"{noun} · {text}"     # FCU "CEILING CASSETTE" is a fan coil
                s = suggest(v.get("trade"), full, assemblies, maps, r.get("key")) or price_item(v.get("trade"), full, items or [], r.get("key"))
                if s:
                    r["assembly"] = s
            _per_size(g, assemblies, items)


def _window_group(g: dict, r: dict, cells: dict, mark: str) -> dict:
    """A window row's condition: one per window type and size, as a door's is ("WN-SLIDER 4-0x3-0"), so windows 1, 4 and
    6, the same slider, are one condition counting three, priced once. Retest 2026-12-16: "Add 8" made WN-1 … WN-8 at 1 EA
    each while the doors grouped into 4. A row with neither a type nor a size keeps its own mark ("WN-3")."""
    import doors_windows_takeoff as dwt
    import wall_openings as wo
    typ = next((str(cells.get(h) or "").strip() for h in g.get("headers") or list(cells)
                if WINDOW_TYPE.match(str(h).strip()) and str(cells.get(h) or "").strip() not in ("", "-", "--")), "")
    typ = re.sub(r"\s+", " ", typ.upper())[:24].strip()
    w, h, text = wo._size(cells)
    size = dwt._size_label({"w_ft": w, "h_ft": h, "size_text": text})
    sized = not size.startswith("size not")
    if not typ and not sized:
        return {"tag": f"WN-{mark}", "what": r.get("what") or ""}
    words = " · ".join(p for p in ("Window", typ, size if sized else "") if p)
    return {"tag": dwt.condition_tag("WN", (typ, size)), "what": words}


def opening_groups(trades: list[dict]) -> None:
    """Each door schedule row's condition: one per door type and size, as the doors & windows takeoff names it
    ("DR-A 3-0x6-8", doors_windows_takeoff.condition_tag), so doors 1, 3 and 5 of type A 3'-0" x 6'-8" are one condition
    counting three doors, priced once. Live 2026-12-14 (Porterville ADU): every mark was its own condition ("Door 1" …
    "Door 8"), and the price typed on door 3 left door 5, the same door, needing a price. A window row groups the same way by its
    type and size (_window_group: "WN-SLIDER 4-0x3-0"). In place: row["group"] = {"tag", "what"}; a row with no size or type keeps its
    own mark."""
    import doors_windows_takeoff as dwt
    import wall_openings as wo
    for v in trades:
        for g in v.get("tables") or []:
            if g.get("kind") not in ("door", "window") or not g.get("items"):
                continue
            for r in g.get("rows") or []:
                cells = {str(k): str(x or "") for k, x in (r.get("cells") or {}).items()}
                mark = str(r.get("key") or "").strip()
                if not mark:
                    continue
                if g["kind"] == "window":
                    r["group"] = _window_group(g, r, cells, mark)
                    continue
                w, h, text = wo._size(cells)
                row = {"mark": mark, "cells": cells, "w_ft": w, "h_ft": h, "size_text": text}
                typ, size = dwt.door_group_key(row)
                if typ in ("", "-") and size.startswith("size not"):
                    continue
                r["group"] = {"tag": dwt.condition_tag("DR", (typ if typ != "-" else "", size)),
                              "what": (f"Door type {typ}, {size}" if typ not in ("", "-") else f"Door {size}")}
