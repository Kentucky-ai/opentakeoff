"""Manufacturer coverage lookup: a container-priced material with no coverage, answered from the manufacturer's own words.

A material sold per bag, pail, kit, roll, box, carton, tube, stick or unit cannot be ordered off a measured SF / LF
until someone states how much one of them covers (engines/takeoff.purchase_unit_gap). Instead of asking the person to
dig through a data sheet, the assistant (find_manufacturer_coverage) or the price-list import's Check step asks the
control plane's metered search (controlplane/app/web_lookup.py: manufacturer / spec-distributor domains only, each
search charged to the company's AI credits) and gets back the pages' own text.

This module turns that text into candidates. A figure is taken ONLY from a quoted sentence ("40-50 sq. ft. per 50 lb
bag with a 1/2 x 1/2 in. trowel"), never from the model's answer, and each candidate carries its URL, the exact quote,
the date it was retrieved and the conditions the quote assumes (trowel notch, tile size, joint width, thickness). A
published range defaults to its LOW end (fewer square feet per bag = more bags ordered: the conservative end) and says
so. A job condition that differs from the quote's is flagged; a figure stated per another unit (per gallon on a pail
line) is shown but not applicable until the person says how many go in one. Nothing found = "none found", never a
guess.

Nothing here writes. Applying a candidate is the person's approval of propose_coverage_edit (protected_actions), which
reads the candidate back from the saved lookup by id, so the coverage, URL and quote on the estimate or price-list
item are exactly the ones the search returned.

Self-hosted workspaces (no control plane) answer that the lookup needs the hosted AI gateway: the tenant's own key is
not used for web search, so no unmetered or unaudited search runs.
"""
from __future__ import annotations

import durable
import hashlib
import json
import math
import re
import threading
import time
from datetime import datetime, timezone
from pathlib import Path

# The sales units a coverage converts a measured SF / LF into (the request's list, plus the import check's spellings).
CONTAINER_UNITS = frozenset({"bag", "pail", "bucket", "kit", "roll", "box", "carton", "ctn", "tube", "stick", "unit",
                             "gal", "qt", "case", "can", "cartridge", "pkg", "package", "drum", "sack", "jug", "sausage"})
_UNIT_WORDS = {"bags": "bag", "sack": "bag", "sacks": "bag", "pails": "pail", "buckets": "pail", "bucket": "pail",
               "kits": "kit", "rolls": "roll", "boxes": "box", "cartons": "carton", "ctn": "carton", "ctns": "carton",
               "tubes": "tube", "cartridge": "tube", "cartridges": "tube", "sausage": "tube", "sticks": "stick",
               "units": "unit", "gallon": "gal", "gallons": "gal", "gals": "gal", "quart": "qt", "quarts": "qt",
               "cases": "case", "cans": "can", "jug": "jug", "jugs": "jug", "pkg": "package", "packages": "package"}
DETAIL_KEYS = ("trowel", "tile_size", "joint_width", "thickness", "substrate", "application")
LOOKUP_TTL_S = 7 * 24 * 3600
MAX_SAVED = 200
_LOCK = threading.Lock()
TRANSPORT = None            # tests: an httpx transport standing in for the control plane


class LookupUnavailable(Exception):
    def __init__(self, status: int, code: str, message: str):
        self.status, self.code, self.message = status, code, message
        super().__init__(message)


def unit_word(u: str) -> str:
    from modules.estimator_guide.engines.takeoff import norm_unit
    t = str(u or "").strip().lower().rstrip(".")
    t = _UNIT_WORDS.get(t, t)
    if t in CONTAINER_UNITS:
        return t
    n = norm_unit(t)
    return _UNIT_WORDS.get(n, n) or t


def is_container(u: str) -> bool:
    return unit_word(u) in CONTAINER_UNITS


# ── reading figures out of the quoted text ─────────────────────────────────────────────────────────────────────────
_NUM = r"\d{1,5}(?:[.,]\d+)?"
_MEASURE = (r"(?P<m>sq\.?\s*ft\.?|square\s+f(?:ee|oo)t|sf\b|ft\.?\s*(?:²|2\b)|ft\^2|lin(?:ear|\.)?\s*f(?:ee)?t\.?|"
            r"linear\s+f(?:ee|oo)t|lf\b|l\.f\.|feet\b|ft\b)")
_FIGURE = re.compile(r"(?P<lo>" + _NUM + r")(?:\s*(?:-|–|—|to)\s*(?P<hi>" + _NUM + r"))?\s*" + _MEASURE, re.I)
_PER = re.compile(r"^\s*(?:\([^)]{0,40}\)\s*)?(?:of\s+\w+\s+)?(?:per|/|each|for\s+(?:one|each|a|1))\s+"
                  r"(?P<size>(?:\d+(?:\.\d+)?\s*-?\s*(?:lb|lbs|kg|oz|gal|gallon|qt|l|liter|litre|ft|in)\.?\s*(?:\([^)]{0,20}\)\s*)?)?)"
                  r"(?P<u>[a-z]+)", re.I)
_BEFORE = re.compile(r"(?:one|each|a|1|per)\s+(?P<size>(?:\d+(?:\.\d+)?\s*-?\s*(?:lb|lbs|kg|oz|gal|qt|l|ft)\.?\s*)?)"
                     r"(?P<u>[a-z]+)\s+(?:will\s+)?(?:covers?|yields?|provides?|does|treats?)\b(?:\s*(?:approx(?:imately|\.)?|about|up\s+to|roughly|~))?\s*$", re.I)
_FRACTION = r"\d+(?:\s*-\s*\d+)?(?:/\d+)?|\d*\.\d+"
_TROWEL = re.compile(r"(?P<a>" + _FRACTION + r")\s*(?:\"|”|in\.?|inch(?:es)?)?\s*[x×]\s*(?P<b>" + _FRACTION + r")"
                     r"(?:\s*[x×]\s*(?P<c>" + _FRACTION + r"))?\s*(?:\"|”|in\.?|inch(?:es)?)?\s*(?:\([^)]{0,20}\)\s*)?"
                     r"(?P<kind>square|sq\.?|u|v|slant|euro|notch(?:ed)?)?[- ]*(?:notch(?:ed)?\s*)?(?:trowel|notch)", re.I)
_TILE = re.compile(r"(?P<a>\d+(?:\.\d+)?)\s*(?:\"|”|in\.?|inch(?:es)?)?\s*[x×]\s*(?P<b>\d+(?:\.\d+)?)\s*(?:\"|”|in\.?|inch(?:es)?)?"
                   r"(?:\s*[x×]\s*(?P<c>" + _FRACTION + r")\s*(?:\"|”|in\.?)?)?\s*(?:\([^)]{0,20}\)\s*)?(?:[a-z]+\s+){0,2}tiles?", re.I)
_JOINT = re.compile(r"(?P<a>" + _FRACTION + r")\s*(?:\"|”|in\.?|inch(?:es)?)\s*(?:\([^)]{0,20}\)\s*)?(?:wide\s+)?(?:grout\s+)?joints?", re.I)
_THICK = re.compile(r"(?P<a>" + _FRACTION + r")\s*(?:\"|”|in\.?|inch(?:es)?|mm)\s*(?:\([^)]{0,20}\)\s*)?(?:thick|thickness|depth|deep)", re.I)


def _num(text: str) -> "float | None":
    try:
        v = float(str(text).replace(",", ""))
        return v if math.isfinite(v) and v > 0 else None
    except ValueError:
        return None


def fraction(text: str) -> "float | None":
    """'1/4' -> 0.25, '3-1/2' -> 3.5, '.5' -> 0.5."""
    t = str(text or "").strip().replace("”", "").replace('"', "")
    m = re.fullmatch(r"(?:(\d+)\s*[- ]\s*)?(\d+)/(\d+)", t)
    if m:
        whole = float(m.group(1) or 0)
        return whole + float(m.group(2)) / float(m.group(3)) if float(m.group(3)) else None
    return _num(t)


def _conditions(text: str) -> dict:
    out = {}
    m = _TROWEL.search(text)
    if m:
        out["trowel"] = {"text": " ".join(m.group(0).split()),
                         "value": tuple(fraction(x) for x in (m.group("a"), m.group("b"), m.group("c")) if x)}
    m = _TILE.search(text)
    if m:
        out["tile_size"] = {"text": " ".join(m.group(0).split()), "value": tuple(sorted((float(m.group("a")), float(m.group("b")))))}
    m = _JOINT.search(text)
    if m:
        out["joint_width"] = {"text": " ".join(m.group(0).split()), "value": fraction(m.group("a"))}
    m = _THICK.search(text)
    if m:
        out["thickness"] = {"text": " ".join(m.group(0).split()), "value": fraction(m.group("a"))}
    return out


def job_conditions(details: dict) -> dict:
    """The job's own conditions, parsed the way the quote's are (a trowel '1/2 x 1/2', a tile '24x24', a joint '1/8')."""
    out = {}
    for key in ("trowel", "tile_size", "joint_width", "thickness"):
        raw = str((details or {}).get(key) or "").strip()
        if not raw:
            continue
        if key == "trowel":
            parts = [fraction(p) for p in re.split(r"\s*[x×]\s*", re.sub(r"(?i)(square|sq\.?|u|v|notch(ed)?|trowel|in\.?|\"|”)", " ", raw).strip()) if p.strip()]
            value = tuple(p for p in parts if p) or None
        elif key == "tile_size":
            parts = [_num(p) for p in re.findall(r"\d+(?:\.\d+)?", raw)[:2]]
            value = tuple(sorted(p for p in parts if p)) if len(parts) == 2 and all(parts) else None
        else:
            m = re.search(_FRACTION, raw)
            value = fraction(m.group(0)) if m else None
        out[key] = {"text": raw, "value": value}
    return out


def _differs(published: dict, job: dict) -> list[dict]:
    out = []
    for key, mine in job.items():
        theirs = published.get(key)
        if theirs is None:
            out.append({"condition": key, "job": mine["text"], "published": None,
                        "note": f"the quote does not state a {key.replace('_', ' ')}; check the data sheet for the job's {mine['text']}"})
        elif mine["value"] is not None and theirs["value"] is not None and not _same(mine["value"], theirs["value"]):
            out.append({"condition": key, "job": mine["text"], "published": theirs["text"],
                        "note": f"published for {theirs['text']}, the job is {mine['text']}: the figure may not hold"})
    return out


def _same(a, b) -> bool:
    if isinstance(a, tuple) or isinstance(b, tuple):
        a, b = tuple(a) if isinstance(a, tuple) else (a,), tuple(b) if isinstance(b, tuple) else (b,)
        return len(a) == len(b) and all(abs(x - y) < 1e-6 for x, y in zip(a, b))
    return abs(a - b) < 1e-6


_ABBREV = {"sq", "ft", "lb", "lbs", "in", "oz", "approx", "no", "gal", "qt", "kg", "min", "max", "e.g", "i.e", "lin", "pkg",
           "dia", "nom", "vs", "u.s", "fig", "ca"}


def _segments(text: str) -> list[str]:
    """Sentences and list items (a ";" or a bullet ends one); "sq. ft. (8.4 m2)" is not a sentence end."""
    out, start = [], 0
    for m in re.finditer(r";\s*|\n+|•|\.\s+(?=[A-Z])", text):
        if m.group(0).startswith("."):
            word = re.search(r"([A-Za-z.]+)$", text[start:m.start()])
            if word and word.group(1).lower().strip(".") in _ABBREV:
                continue
        out.append(text[start:m.start() + (1 if m.group(0).startswith(".") else 0)])
        start = m.end()
    out.append(text[start:])
    return [s for s in out if s.strip()]


def figures(quote: str) -> list[dict]:
    """Every coverage figure a quote prints: {low, high, measure SF|LF, per (as printed), per_unit, conditions, text}.
    A figure counts only with its sales unit beside it ("per 50 lb bag", "one roll covers"); a bare "40 sq ft" is not
    a coverage."""
    out = []
    for seg in _segments(quote):
        for m in _FIGURE.finditer(seg):
            measure_word = m.group("m").lower()
            measure = "LF" if re.match(r"lin|lf|l\.f", measure_word) else "SF"
            if re.fullmatch(r"(feet|ft)", measure_word.strip(" .")):
                continue   # a bare "ft" is a length or a height, not an area or a stated LF yield
            after = _PER.match(seg[m.end():])
            before = _BEFORE.search(seg[max(0, m.start() - 60):m.start()])
            hit = after or before
            if not hit:
                continue
            per_unit = unit_word(hit.group("u"))
            if per_unit not in CONTAINER_UNITS:
                continue
            lo, hi = _num(m.group("lo")), _num(m.group("hi") or m.group("lo"))
            if lo is None or hi is None:
                continue
            lo, hi = min(lo, hi), max(lo, hi)
            size = " ".join((hit.group("size") or "").split())
            # the conditions closest to this figure: the text from the figure back to the previous figure, else the segment
            prev_end = max([f.end() for f in _FIGURE.finditer(seg[:m.start()])] or [0])
            near = _conditions(seg[prev_end:m.end() + (after.end() if after else 0) + 60]) or _conditions(seg)
            out.append({"low": lo, "high": hi, "measure": measure, "per": f"{size} {hit.group('u')}".strip(),
                        "per_unit": per_unit, "conditions": near, "text": seg.strip()[:600]})
    return out


def candidates(quotes: list[dict], *, sales_unit: str = "", details: "dict | None" = None, retrieved_at: str = "") -> list[dict]:
    want = unit_word(sales_unit) if sales_unit else ""
    job = job_conditions(details or {})
    out, seen = [], set()
    for q in quotes:
        for f in figures(q.get("quote") or ""):
            key = (q.get("url"), f["low"], f["high"], f["per_unit"], f["measure"])
            if key in seen:
                continue
            seen.add(key)
            ranged = f["high"] > f["low"]
            unit_ok = not want or f["per_unit"] == want
            cid = hashlib.sha256(json.dumps([q.get("url"), q.get("quote"), f["low"], f["high"], f["per_unit"]]).encode()).hexdigest()[:12]
            c = {"id": cid, "coverage": f["low"], "coverage_unit": f["measure"], "per": f["per"], "per_unit": f["per_unit"],
                 "range": [f["low"], f["high"]] if ranged else None,
                 "conservative": ranged,
                 "url": q.get("url"), "title": q.get("title") or "", "quote": q.get("quote"), "retrieved_at": retrieved_at,
                 "assumes": {k: v["text"] for k, v in f["conditions"].items()},
                 "differs": _differs(f["conditions"], job),
                 "applies": unit_ok}
            if ranged:
                c["range_note"] = (f"published {f['low']:g}-{f['high']:g} {f['measure']} per {f['per']}: the low end "
                                   f"({f['low']:g}) is used, so the order is not short; the high end gives "
                                   f"{f['high'] / f['low']:.2f}x fewer {f['per_unit']}s")
            if not unit_ok:
                c["why_not"] = (f"stated per {f['per']}, the line is sold per {sales_unit}: not converted — ask how many "
                                f"{f['per_unit']}s are in one {sales_unit}, or use a figure stated per {sales_unit}")
            out.append(c)
    # stated per the line's own unit first, then those matching the job's conditions, then the source order
    return sorted(out, key=lambda c: (not c["applies"], len(c["differs"])))


# ── the metered search ───────────────────────────────────────────────────────────────────────────────────────────────
def mode() -> str:
    import claude
    return "gateway" if claude.hosted_enabled() else "self_host"


def _control() -> "tuple[str, str]":
    import claude
    return claude.hosted_url(), claude.hosted_token()


def search(manufacturer: str, product: str, sales_unit: str, details: dict) -> dict:
    """One call to the control plane's metered lookup. Raises LookupUnavailable with the refusal to report."""
    import httpx
    import ai_context
    if mode() != "gateway":
        raise LookupUnavailable(503, "needs_hosted_gateway", (
            "Manufacturer coverage lookup runs through the hosted AI gateway (metered web search on manufacturer sites). "
            "This workspace is self-hosted, so no search ran. State the coverage from the data sheet instead."))
    body = {"manufacturer": manufacturer, "product": product, "sales_unit": sales_unit,
            "details": {k: v for k, v in (details or {}).items() if v not in (None, "")}}
    url, token = _control()
    headers = {"Authorization": "Bearer " + token, **ai_context.headers()}
    try:
        with httpx.Client(timeout=150.0, transport=TRANSPORT) as c:
            r = c.post(url + "/v1/tenant/web/manufacturer-lookup", json=body, headers=headers)
            if r.status_code in (401, 403):
                import ka_account
                if ka_account.expired_token(r.status_code, r):     # refreshed once, sent again
                    fresh = ka_account.refreshed_token()
                    if fresh:
                        r = c.post(url + "/v1/tenant/web/manufacturer-lookup", json=body,
                                   headers={**headers, "Authorization": "Bearer " + fresh})
    except httpx.HTTPError:
        raise LookupUnavailable(502, "upstream_unavailable", "The manufacturer search did not answer; nothing was charged "
                                                              "beyond what the control plane reports.")
    try:
        js = r.json()
    except ValueError:
        js = {}
    if r.status_code != 200:
        err = js.get("error") if isinstance(js.get("error"), dict) else {}
        raise LookupUnavailable(r.status_code, str(err.get("code") or f"http_{r.status_code}"),
                                str(err.get("message") or "The manufacturer search was refused."))
    return js


def _store_path(project_id: "str | None") -> Path:
    if project_id:
        import store
        return store.PROJECTS_DIR / project_id / "index" / "coverage_lookups.json"
    import company_library as lib
    return lib.root() / "coverage_lookups.json"


def _load(project_id) -> dict:
    p = _store_path(project_id)
    try:
        data = json.loads(p.read_text())
        return data if isinstance(data, dict) else {}
    except (OSError, ValueError):
        return {}


def save(project_id, record: dict) -> None:
    with _LOCK:
        data = _load(project_id)
        now = time.time()
        data = {k: v for k, v in data.items() if now - float(v.get("saved", 0)) < LOOKUP_TTL_S}
        data[record["lookup_id"]] = {**record, "saved": now}
        if len(data) > MAX_SAVED:
            for k in sorted(data, key=lambda k: data[k]["saved"])[:len(data) - MAX_SAVED]:
                data.pop(k)
        p = _store_path(project_id)
        p.parent.mkdir(parents=True, exist_ok=True)
        tmp = p.with_suffix(".tmp")
        tmp.write_text(json.dumps(data))
        durable.os_replace(tmp, p)


def saved_candidate(project_id, lookup_id: str, candidate_id: str) -> "tuple[dict, dict] | None":
    rec = _load(project_id).get(str(lookup_id or ""))
    if not rec or time.time() - float(rec.get("saved", 0)) >= LOOKUP_TTL_S:
        return None
    c = next((c for c in rec.get("candidates") or [] if c.get("id") == candidate_id), None)
    return (rec, c) if c else None


def lookup(project_id: "str | None", *, manufacturer: str = "", product: str, sales_unit: str = "",
           details: "dict | None" = None, item: str = "", finish_tag: str = "") -> dict:
    """Search, read the quotes into candidates, save them for approval, and say what was (not) found."""
    details = {k: " ".join(str(v).split())[:80] for k, v in (details or {}).items() if k in DETAIL_KEYS and v not in (None, "")}
    product, manufacturer = " ".join(str(product or "").split())[:160], " ".join(str(manufacturer or "").split())[:80]
    sales_unit = " ".join(str(sales_unit or "").split())[:20]
    base = {"manufacturer": manufacturer, "product": product, "sales_unit": sales_unit, "details": details,
            "item": item, "finish_tag": finish_tag}
    try:
        js = search(manufacturer, product, sales_unit, details)
    except LookupUnavailable as e:
        return {**base, "status": "unavailable", "code": e.code, "message": e.message, "candidates": [],
                "note": ("No search ran or it was refused, so there is no published coverage to show. Do not guess one. "
                         "Ask the person for each waiting line's figure (SF one bag / pail / gallon covers, from the data "
                         "sheet), then put every line in ONE propose_estimate_changes (kind coverage).")}
    retrieved = str(js.get("retrieved_at") or datetime.now(timezone.utc).isoformat())
    quotes = [q for q in js.get("quotes") or [] if isinstance(q, dict) and q.get("url") and q.get("quote")]
    cands = candidates(quotes, sales_unit=sales_unit, details=details, retrieved_at=retrieved)
    lookup_id = "cov-" + hashlib.sha256(json.dumps([base, retrieved, [c["id"] for c in cands]]).encode()).hexdigest()[:16]
    result = {**base, "lookup_id": lookup_id, "status": "found" if cands else "none_found", "retrieved_at": retrieved,
              "candidates": cands,
              "sources": [{k: r.get(k) for k in ("url", "title", "page_age")} for r in js.get("results") or [] if isinstance(r, dict)][:10],
              "domains_searched": js.get("domains_searched") or [], "searches": js.get("searches"),
              "charged_credits": js.get("charged_credits")}
    if not cands:
        result["note"] = ("None found: the manufacturer pages searched print no coverage figure stated per a sales unit "
                          "for this product. Do not guess one; ask the person for the data sheet's figure.")
        if quotes:
            result["quotes_without_a_figure"] = [{"url": q["url"], "quote": q["quote"][:300]} for q in quotes[:5]]
    else:
        best = cands[0]
        result["note"] = (
            "Coverage figures are the manufacturer's own words (quote + URL). Show the person the quote, its conditions "
            "and any 'differs' flags, and cite the URL. A range defaults to its low (conservative) end; say so. To use one, "
            "call propose_coverage_edit with this lookup_id and the candidate id; the person's approval saves it."
            + ("" if best["applies"] else " No figure is stated per this line's own sales unit; none can be applied "
                                          "without the person's conversion."))
    if any(c["applies"] for c in cands):
        save(project_id, result)
    return result
