"""Vendor pricing join — runtime overlay, dollars NEVER committed.

Dollars stay out of the repo: unit prices are
read/fetched at RUNTIME and joined onto the quantity-only EstimateLines on demand.
Nothing here is persisted into model.json (the workspace audit repo) — priced lines
are returned by the API and rendered, never saved to disk.

Source resolution (first that yields data wins):
  1. SPLINE_PRICING_URL   — vendor-hosted JSON / CSV / HTML, fetched + cached
                            (cache is gitignored backend/pricing.cache.json)
  2. SPLINE_PRICING_FILE  — a local JSON/CSV path; default backend/pricing.local.json
                            (gitignored). Point it at ~/QUD-business-expenses/ for real $.
  3. built-in STUB        — every unit = $1.00, so 'extended' == quantity. Obvious stub;
                            no real-looking dollars anywhere in the repo.

Pricing dict shape (normalized): {
  "source": str, "stub": bool, "currency": "USD", "note": str,
  "flat": float|None,                    # if set, every unit is this price (the stub)
  "items": {normalized_item_label: price},
  "by_role": {role: price},              # fallback when no item match
}

Local/URL JSON may be either that shape, or a flat {label: price} map (→ items).
CSV columns (case-insensitive): one of item|material|label + price|unit_price|cost,
optional role. A row whose first col matches a known role populates by_role instead.
"""
from __future__ import annotations

import hashlib

import csv
import functools
import io
import json
import math
import os
import re
import urllib.request
from datetime import datetime, timezone
from pathlib import Path

_BACKEND_DIR = Path(__file__).resolve().parent
_DEFAULT_FILE = _BACKEND_DIR / "pricing.local.json"
_CACHE_FILE = _BACKEND_DIR / "pricing.cache.json"
_ROLES = {"finish", "weld_rod", "trim", "prep", "adhesive", "primer", "base", "transition", "sundry", "labor"}

STUB = {
    "source": "stub",
    "stub": True,
    "currency": "USD",
    "flat": 1.0,
    "items": {},
    "by_role": {},
    # Shown under the priced estimate, so it names what the estimator can do on the page —
    # not the operator's server settings (SPLINE_PRICING_URL / SPLINE_PRICING_FILE).
    "note": ("Placeholder prices — every unit is $1.00, so each extended cost just mirrors its "
             "quantity. Enter finish prices and labor rates below, or ask your admin to connect "
             "a price list, before trusting the total."),
}


# the note when the sample list is the source but no line is priced from it (main.py's alternates and the agent's priced
# summary say the same)
UNUSED_SAMPLE_NOTE = ("No sample prices were used. Explicit project/company rates are applied where available; "
                      "unresolved lines remain unpriced.")


def _norm(s: str) -> str:
    return re.sub(r"\s+", " ", (s or "").strip().lower())


def scoped_price_key(finish_tag: str, label: str) -> str:
    """A project price override that applies to ONE finish's lines only: "cpt-420 :: install labor". Every condition's
    labor row is usually named the same ("Install labor"), so a label alone changes every finish (owner 2026-10-22:
    "change the carpet labor to $2.10/SY" must change the carpet rows and nothing else). Checked before the plain label."""
    return f"{_norm(finish_tag)} :: {_norm(label)}"


# per-unit price conversion: the price of one `from` unit expressed per `to` unit (1 SY = 9 SF; LF and FT are one unit)
_UNIT_SF = {"sf": 1.0, "sqft": 1.0, "ft2": 1.0, "sy": 9.0, "sqyd": 9.0, "yd2": 9.0}
_UNIT_LF = {"lf": 1.0, "ft": 1.0}


# The same table as frontend/src/lib/estimateGrid.js UNIT_KIND: (kind, size in the kind's base unit).
_UNIT_KIND = {"sf": ("area", 1.0), "sq": ("area", 100.0), "sy": ("area", 9.0), "lf": ("length", 1.0), "ft": ("length", 1.0),
              "cf": ("volume", 1.0), "cy": ("volume", 27.0), "ea": ("count", 1.0)}
# The unit each takeoff measure field is in (frontend EstimateAddLine MEASURES).
_FIELD_UNIT = {"area_sf": "sf", "perimeter_lf": "lf", "wall_sf": "sf", "count": "ea", "volume_cy": "cy"}


def takeoff_qty_in_unit(qty: float, from_unit: str, to_unit: str) -> float | None:
    """A takeoff quantity in `from_unit` expressed in `to_unit`, to the cent; None when the units are not the same kind
    or either is unknown (the caller then keeps the takeoff number as is). An empty line unit means the takeoff's own."""
    to_unit = (to_unit or from_unit or "").strip().lower()
    a, b = _UNIT_KIND.get((from_unit or "").strip().lower()), _UNIT_KIND.get(to_unit)
    if not a or not b or a[0] != b[0]:
        return None
    return round(float(qty) * a[1] / b[1], 2)


def convert_rate(rate: float, from_unit: str, to_unit: str) -> float | None:
    """The same price per a different unit ($2.10/SY -> $0.2333/SF); None when the units do not convert (SF to EA)."""
    a, b = _norm(from_unit).replace(".", ""), _norm(to_unit).replace(".", "")
    if a == b:
        return rate
    for table in (_UNIT_SF, _UNIT_LF):
        if a in table and b in table:
            return rate * table[b] / table[a]
    return None


_PRICE = re.compile(r"\s*(?:US\$|USD|\$)?\s*((?:\d{1,3}(?:,\d{3})+|\d+)(?:\.\d+)?|\.\d+)\s*"
                    r"(?:(?:/|\bper\b)\s*([A-Za-z][A-Za-z. ]{0,15}?)|[A-Za-z][A-Za-z. ]{0,15}?)?\s*$", re.I)


def _to_price(v) -> float | None:
    """A non-negative vendor unit price, or None when the text is not plainly one.

    Accepts "12.50", "$1,234.56", "12.50/SF" and "4.10 per SY". Refuses what used to be
    misread by stripping characters: European "1.234,56" (read as 1.23456), accounting
    negatives "(12.50)" (sign lost), "per 1,000 SF" pack prices (digits concatenated)
    and anything else ambiguous — an unparsed price stays unpriced, never guessed."""
    if v is None or isinstance(v, bool):
        return None
    if isinstance(v, (int, float)):
        value = float(v)
    else:
        match = _PRICE.fullmatch(str(v))
        if not match:
            return None
        value = float(match.group(1).replace(",", ""))
    return value if math.isfinite(value) and value >= 0 else None


def _price_unit(v) -> str:
    """The unit a feed price states ("12.50/SF" -> "sf"), or ""."""
    if isinstance(v, dict):
        return str(v.get("unit") or v.get("uom") or "").strip().lower()
    match = _PRICE.fullmatch(str(v)) if isinstance(v, str) else None
    return (match.group(2) or "").strip().lower() if match else ""


def _add_price(items, units, conflicts, key, price, unit):
    """One keyed feed row. Two rows for one label that disagree are not chosen between."""
    if key in conflicts:
        return
    if key in items and (items[key] != price or units.get(key, "") != unit):
        conflicts.add(key)
        items.pop(key, None)
        units.pop(key, None)
        return
    items[key] = price
    if unit:
        units[key] = unit


def _feed_note(source, items, by_role, conflicts, suffix=""):
    note = f"pricing from {source}{suffix} · {len(items)} items, {len(by_role)} role rates"
    if conflicts:
        shown = ", ".join(sorted(conflicts)[:5]) + ("…" if len(conflicts) > 5 else "")
        note += f" · {len(conflicts)} label(s) listed twice with different prices left unpriced: {shown}"
    return note


def _normalize_pricing(raw: dict | list, source: str) -> dict:
    """Coerce a parsed JSON payload into the normalized pricing dict."""
    items: dict[str, float] = {}
    units: dict[str, str] = {}
    conflicts: set[str] = set()
    by_role: dict[str, float] = {}
    if isinstance(raw, dict) and ("items" in raw or "by_role" in raw):
        for k, v in (raw.get("items") or {}).items():
            raw_price = v if not isinstance(v, dict) else v.get("unit_price", v.get("price"))
            p = _to_price(raw_price)
            if p is not None:
                _add_price(items, units, conflicts, _norm(k), p, _price_unit(v) or _price_unit(raw_price))
        for k, v in (raw.get("by_role") or {}).items():
            p = _to_price(v if not isinstance(v, dict) else v.get("unit_price", v.get("price")))
            if p is not None:
                by_role[str(k)] = p
    elif isinstance(raw, dict):
        for k, v in raw.items():
            if k.startswith("_"):
                continue
            raw_price = v if not isinstance(v, dict) else v.get("unit_price", v.get("price"))
            p = _to_price(raw_price)
            if p is None:
                continue
            if k in _ROLES:
                by_role[k] = p
            else:
                _add_price(items, units, conflicts, _norm(k), p, _price_unit(v) or _price_unit(raw_price))
    return {"source": source, "stub": False, "currency": "USD", "flat": None,
            "items": items, "by_role": by_role, **({"units": units} if units else {}),
            **({"conflicts": sorted(conflicts)} if conflicts else {}),
            "note": _feed_note(source, items, by_role, conflicts)}


def _parse_csv(text: str, source: str) -> dict:
    items: dict[str, float] = {}
    units: dict[str, str] = {}
    conflicts: set[str] = set()
    by_role: dict[str, float] = {}
    reader = csv.DictReader(io.StringIO(text))
    for row in reader:
        low = { (k or "").strip().lower(): v for k, v in row.items() }
        label = (low.get("item") or low.get("material") or low.get("label") or low.get("role") or "").strip()
        raw_price = low.get("unit_price") or low.get("price") or low.get("cost")
        price = _to_price(raw_price)
        if not label or price is None:
            continue
        if label.lower() in _ROLES:
            by_role[label.lower()] = price
        else:
            unit = str(low.get("unit") or low.get("uom") or "").strip().lower() or _price_unit(raw_price)
            _add_price(items, units, conflicts, _norm(label), price, unit)
    return {"source": source, "stub": False, "currency": "USD", "flat": None,
            "items": items, "by_role": by_role, **({"units": units} if units else {}),
            **({"conflicts": sorted(conflicts)} if conflicts else {}),
            "note": _feed_note(source, items, by_role, conflicts)}


def _parse_html(text: str, source: str) -> dict:
    """Best-effort: pull (label, $price) pairs from table rows. The real vendor page
    will pin this down — for now grab any <tr> with a text cell + a $-number cell."""
    items: dict[str, float] = {}
    for tr in re.findall(r"<tr[^>]*>(.*?)</tr>", text, re.I | re.S):
        cells = [re.sub(r"<[^>]+>", "", c).strip() for c in re.findall(r"<t[dh][^>]*>(.*?)</t[dh]>", tr, re.I | re.S)]
        label = next((c for c in cells if c and not re.search(r"\$?\d", c)), "")
        price = next((_to_price(c) for c in cells if re.search(r"\$\s*\d", c)), None)
        if label and price is not None:
            items[_norm(label)] = price
    return {"source": source, "stub": False, "currency": "USD", "flat": None,
            "items": items, "by_role": {},
            "note": f"pricing from {source} (HTML best-effort) · {len(items)} items"}


def _load_file(path: Path) -> dict | None:
    # A missing path, a directory or an unreadable file is "no price list here", never a crash.
    try:
        if not path.is_file():
            return None
        text = path.read_text()
    except (OSError, UnicodeDecodeError):
        return None
    if path.suffix.lower() == ".csv":
        return _parse_csv(text, f"file:{path.name}")
    try:
        raw = json.loads(text)
    except ValueError:
        return None
    # Native pricing payload (e.g. from scripts/build_pricing.py) — trust as-is.
    if isinstance(raw, dict) and ("finish_products" in raw or "finish_by_category" in raw):
        raw.setdefault("source", f"file:{path.name}")
        raw.setdefault("stub", False)
        raw.setdefault("currency", "USD")
        return raw
    return _normalize_pricing(raw, f"file:{path.name}")


_BUCKET = {
    "lvt": "vinyl", "vct": "vinyl", "sheet_vinyl": "vinyl", "rubber": "vinyl",
    "ceramic": "tile", "porcelain": "tile", "stone": "tile",
    "carpet_tile": "carpet", "carpet": "carpet",
}


def _flooring_bucket(flooring_type: str) -> str:
    return _BUCKET.get(flooring_type, "")


def _load_url(url: str) -> dict | None:
    try:
        req = urllib.request.Request(url, headers={"User-Agent": "OpenTakeoff/pricing"})
        with urllib.request.urlopen(req, timeout=8) as resp:  # noqa: S310 — operator-supplied URL
            ctype = (resp.headers.get("Content-Type") or "").lower()
            body = resp.read().decode("utf-8", errors="replace")
        if "json" in ctype or body.lstrip()[:1] in "{[":
            parsed = _normalize_pricing(json.loads(body), f"url:{url}")
        elif "csv" in ctype or url.lower().endswith(".csv"):
            parsed = _parse_csv(body, f"url:{url}")
        else:
            parsed = _parse_html(body, f"url:{url}")
        parsed["fetched_at"] = datetime.now(timezone.utc).isoformat()
        _CACHE_FILE.write_text(json.dumps(parsed, indent=2))  # gitignored cache
        return parsed
    except Exception:  # noqa: BLE001 — fall back to cache/file/stub, never crash pricing
        if _CACHE_FILE.exists():
            try:
                return json.loads(_CACHE_FILE.read_text())
            except ValueError:
                return None
        return None


def _cached_url_pricing() -> dict | None:
    """The last price list fetched from SPLINE_PRICING_URL, read from the cache only."""
    if _CACHE_FILE.exists():
        try:
            return json.loads(_CACHE_FILE.read_text())
        except ValueError:
            return None
    return None


def load_pricing(*, offline: bool = False) -> dict:
    """The active price list. `offline=True` never touches the network: a configured
    SPLINE_PRICING_URL is read from its cache only (no 8 s fetch, no cache rewrite) —
    for read-only views like readiness that run on every page mount."""
    url = os.getenv("SPLINE_PRICING_URL", "").strip()
    if url:
        got = _cached_url_pricing() if offline else _load_url(url)
        if got and (got.get("items") or got.get("by_role")):
            return got
    file_path = Path(os.getenv("SPLINE_PRICING_FILE", "").strip() or _DEFAULT_FILE)
    got = _load_file(file_path)
    if got and (got.get("items") or got.get("by_role")):
        return got
    import settings
    if settings.get_settings().get("stub_mode") == "unpriced":
        return {**STUB, "flat": None, "note": "No price list — unmatched lines are unpriced."}
    return dict(STUB)


# ── a SPEC'd row prices off its PRODUCT, not off its label ───────────────────
# `product_key` is the exact identity of what will be ordered — the estimator picked
# it from the Sourcebook. The rate card is keyed by the label the company's own sheet uses,
# and the two spell the same product differently: a spec'd row reads "Keraflex SG
# (44 lb bag)" while the card carries "mapei keraflex sg 44# gray". So the label join
# missed a rate that was sitting right there, and a bid's mortar and grout bags
# priced at nothing.
#
# The bridge is `rate_card_key` on the Sourcebook product — identity, never a dollar (the
# Sourcebook stays dollar-free and the number never leaves the runtime feed). Exact
# key, or a PREFIX for a product carded once per colour. Nothing is fuzzy-matched:
# a prefix whose matches DISAGREE on price refuses, because choosing among them would
# be the guess this exists to avoid.


@functools.lru_cache(maxsize=1)
def _rate_card_keys_by_product() -> dict:
    """{sourcebook product key: its stated rate_card_key}. Empty if the Sourcebook is
    absent — a missing product layer is a feature that isn't there, never an error."""
    try:
        from modules.estimator_guide import sourcebook
        return {p["key"]: _norm(p["rate_card_key"]) for p in sourcebook.all_products()
                if p.get("key") and p.get("rate_card_key")}
    except Exception:
        return {}


def _product_price(product_key: str, pricing: dict) -> tuple[float | None, str]:
    """The card price for a spec'd product, or (None, "") when it cannot be resolved
    WITHOUT guessing."""
    pk = _rate_card_keys_by_product().get((product_key or "").strip())
    if not pk:
        return None, ""
    items = pricing.get("items") or {}
    if pk in items:
        return items[pk], f"product:{product_key}"
    hits = {v for k, v in items.items() if k.startswith(pk)}
    if len(hits) == 1:                      # every carded colour agrees — one price
        return hits.pop(), f"product:{product_key}"
    return None, ""                         # nothing, or they disagree: do not choose


def _price_label(ln) -> str:
    """The label a line PRICES under. An attic-stock line is the same product as the
    row it came from — it just carries a "— attic stock (3%)" suffix so the estimator
    can see it — so it must join the rate card under the parent label or it silently
    falls through to a role default and the maintenance material gets mispriced."""
    return getattr(ln, "parent_item", "") or ln.item


def unit_price_for(line, pricing: dict) -> tuple[float | None, str]:
    if pricing.get("flat") is not None:
        return pricing["flat"], "stub"
    price, how = _product_price(getattr(line, "product_key", ""), pricing)
    if price is not None:
        return price, how
    key = _norm(_price_label(line))
    if key in pricing.get("items", {}):
        return _keyed_price(pricing, key, line)
    # No role-rate guess: a line that matches no keyed
    # price stays UNPRICED and is counted as such. A role default reads as a
    # complete estimate to whoever picks the sheet up next, and it isn't one.
    return None, "unmatched"


def _price_line(ln, pricing, scope_by_id, products_by_id) -> tuple[float | None, str]:
    if pricing.get("flat") is not None:
        return pricing["flat"], "stub"
    finish_products = pricing.get("finish_products", {})
    # Finish field material is priced off the scope's actual product (MSI match)
    # or a keyed card row — NEVER a per-category median. The median was a guess
    # dressed as a price: a made-up per-SF "vinyl" price on a line nobody quoted read as a
    # complete estimate. Unmatched stays
    # unmatched; the estimator sees the blank and keys the quote.
    # A bid alternate's finish row is a different product from the scope's specified one
    # (the VE plank in lieu of the spec plank): it never joins the scope product's price.
    if ln.role == "finish" and finish_products and not getattr(ln, "alternate", ""):
        si = scope_by_id.get(ln.scope_item_ref)
        prod = products_by_id.get(si.product_ref) if (si and si.product_ref) else None
        pname = _norm(getattr(prod, "name", "")) if prod else ""
        if pname:
            for tok, info in finish_products.items():
                if tok and tok in pname:
                    return info.get("price_sf"), f"product:{tok}"
    price, how = _product_price(getattr(ln, "product_key", ""), pricing)
    if price is not None:
        return price, how
    key = _norm(_price_label(ln))
    if key in pricing.get("items", {}):
        return _keyed_price(pricing, key, ln)
    return None, "unmatched"


def _keyed_price(pricing, key, line):
    """A keyed feed price for this line. A feed row that states its unit prices only a
    line in the same measure (SF/SY convert exactly); otherwise it stays unpriced."""
    unit = (pricing.get("units") or {}).get(key)
    if not unit:
        return pricing["items"][key], "item"
    from price_sources import _unit_factor
    factor = _unit_factor(unit, getattr(line, "unit", ""))
    if factor is None:
        return None, "feed_unit_mismatch"
    return pricing["items"][key] * factor, "item"


def _qty_context(ln, scope=None) -> dict:
    """What the quantity is measured AGAINST, beside it — additive, quantities only. A roll-goods
    finish prices its cut plan and carries the net it covers (base_qty) plus the plan in words
    (qty_note), so a priced line never shows a cut quantity without the net it came from."""
    out: dict = {}
    if getattr(ln, "qty_note", ""):
        out["qty_note"] = ln.qty_note
        out["base_qty"] = ln.base_qty
    # Preserve the historical Flooring response; authored trade assemblies opt in
    # through their stable scope reference, never a display tag.
    if ln.recipe == "_manual" and scope is not None and scope.trade:
        out["quantity_path"] = {"basis": ln.basis, "net_basis": ln.base_qty,
            "waste_pct": ln.waste_pct, "coverage": ln.coverage,
            "purchase_quantity": ln.qty, "purchase_unit": ln.unit, "rationale": ln.rationale}
    return out


def _coverage_context(ln) -> dict:
    """A container-priced line waiting on its coverage says so (the estimate offers "Look up manufacturer coverage");
    a line ordered from a looked-up coverage carries the note naming its source."""
    from modules.estimator_guide.engines.takeoff import COVERAGE_NOTE
    notes = list(getattr(ln, "notes", None) or [])
    if ln.needs_qty and any(COVERAGE_NOTE in n for n in notes):
        return {"coverage_needed": True}
    source = next((n for n in notes if n.startswith("coverage ") and " from " in n and "published data" in n), None)
    return {"coverage_source": source} if source else {}


def is_unassigned_tag(tag) -> bool:
    """A takeoff's holding tag for floor no finish was given to (floor_auto.UNASSIGNED, "UNASSIGNED FLOOR"): the same
    test the proposal uses (proposal_export.is_unassigned)."""
    import re as _re
    return _re.sub(r"[^A-Z0-9]", "", str(tag or "").upper()).startswith("UNASSIGNED")


def price_model(model, pricing: dict | None = None, *, scenario: str | None = None,
                alternates: bool = True) -> dict:
    """Join unit prices onto the model's estimate lines. Returns priced lines +
    totals. Does NOT mutate or persist the model — pure runtime overlay.

    Bid alternates (modules/estimator_guide/alternates.py) never enter these totals: an
    add-on that exists only in an alternate is left out here (`scenario` None = the base
    bid), and when the model has any alternates the result gains an `alternates` list —
    each one priced as (bid with it accepted) − (this base bid), same margins, tax and
    freight. A job with no alternates returns exactly what it always did, plus an empty
    list. `alternates=False` is the pricer calling itself for one scenario."""
    from modules.estimator_guide.alternates import has_alternates, item_in
    pricing = pricing or load_pricing()
    import costbook
    from markup import TYPED_QTY_PLACES, cents, default_stack, line_amount, typed_qty
    import price_sources
    import store
    record = store.get_project(model.project_id) or {}
    book = costbook.for_project(model.project_id, record)   # frozen once the bid is submitted
    materials = record.get("materials") or []
    category_costs = {cat: 0.0 for cat in costbook.CATEGORIES}
    taxable_costs = {cat: 0.0 for cat in costbook.CATEGORIES}
    by_cost_code = {}
    labor_hours = crew_days = crew_hours = worker_hours = 0.0
    new_categories = False

    # Every priced line, at its printed cost: what the markups run over, line by line (markup.rollup), so each line's
    # selling price is its own cost marked up and rounded once, and a section is the sum of its lines.
    cost_lines: list[dict] = []

    from markup import dec
    rounding = rounding_method(model)

    def line_cost(q, p, places=2):
        """(the line's printed cost, the cost the bid math carries). per_line: printed quantity x printed unit cost, to
        the cent, both. sheet: quantity x unit cost unrounded (printed to the cent); sheet_rows: rounded to the cent.
        `places`: the quantity's printed decimals (a typed quantity's TYPED_QTY_PLACES, markup.typed_qty)."""
        if rounding == "per_line":
            ext_ = line_amount(q, p, places)
            return ext_, ext_
        exact = dec(q) * dec(p)
        return cents(exact), (dec(cents(exact)) if rounding == "sheet_rows" else exact)

    def bucket(info, amount, line_id, role, exact=None):
        category = info["cost_category"]   # always a known bucket — see _known_category
        category_costs[category] = round(category_costs[category] + amount, 2)
        if info.get("taxable", True):
            taxable_costs[category] = round(taxable_costs[category] + amount, 2)
        code = info.get("cost_code") or "Unassigned"
        by_cost_code[code] = round(by_cost_code.get(code, 0.0) + amount, 2)
        exact = amount if exact is None else exact
        cost_lines.append({"id": line_id, "category": category, "role": role, "cost": amount,
                           "taxable_cost": amount if info.get("taxable", True) else 0.0,
                           **({"exact": exact, "taxable_exact": exact if info.get("taxable", True) else 0}
                              if rounding != "per_line" else {})})

    scope_by_id = {s.id: s for s in model.scope_items}
    import package_cost_policy
    current_packages = package_cost_policy.packages(record)
    products_by_id = {p.id: p for p in model.products}
    labor_only = bool(getattr(model, "labor_only", False))   # install-only: owner furnishes all material
    labor_ov = getattr(model, "labor_rate_overrides", {}) or {}   # this-project labor rate overrides
    finish_ov = getattr(model, "finish_price_overrides", {}) or {}  # this-project finish prices (typed rep quotes)
    lines: list[dict] = []
    grand = 0.0
    by_finish: dict[str, float] = {}
    by_scope: dict[str, dict] = {}
    tag_counts = {}
    for scope in model.scope_items:
        tag_counts[scope.finish_tag] = tag_counts.get(scope.finish_tag, 0) + 1
    scope_identity = any(scope.trade or scope.work_package_id or tag_counts.get(scope.finish_tag, 0) > 1 for scope in model.scope_items)
    by_role: dict[str, float] = {}
    unpriced = 0
    tbd = 0
    method = pricing_method(model)
    installed = _installed_scopes(model) if method == "installed" else {}
    installed_raw = 0.0
    installed_lines: list[dict] = []
    bare_model = None   # the model without typed prices, built only when a line has one (library_price below)
    import estimate_matching
    # Each scope's own product, as the documents named it (its finish/base/transition line) and its code: what a labor
    # line is checked against (estimate_matching.labor_conflict, audit #32).
    product_texts: dict[str, list[str]] = {}
    for ln in model.estimate_lines:
        if ln.role in ("finish", "base", "transition") and ln.scope_item_ref:
            product_texts.setdefault(ln.scope_item_ref, []).append(ln.item)
    for scope in model.scope_items:
        product_texts.setdefault(scope.id, []).append(scope.finish_tag)
    line_ov = getattr(model, "line_overrides", {}) or {}
    legacy_units = None
    # a line the estimator priced with a company item ("Use a company price", estimating_edits line_override cost_item):
    # it is that item's line now, priced from it and carrying its labor twin (tester 2026-12-15: a door line priced from
    # the Library read "this bid only" and lost its labor offer, as the pick was stored as a bare price for the bid)
    bound = {k: str(v["cost_item"]) for k, v in line_ov.items() if isinstance(v, dict) and v.get("cost_item")}
    if bound:
        items_now = book.get("items") or {}
        model = model.model_copy(update={"estimate_lines": [
            ln.model_copy(update={"cost_item_ref": bound[line_key(ln)]})
            if ln.role != "labor" and (items_now.get(bound.get(line_key(ln), "")) or {}).get("category") not in (None, "labor") else ln
            for ln in model.estimate_lines]})
    line_meta: dict[str, dict] = {}
    typed_labor = line_labor_rows(model)
    line_labor = {ln.id: parent for ln, parent in typed_labor}
    # a material priced from a Library item whose labor twin carries install hours: that twin is its labor (bug 38 / the
    # price-book drop), carried as a labor line even before it has a rate (twin_labor_rows)
    twin_labor = twin_labor_rows(model, book, {parent for _, parent in typed_labor})
    twin_of = {ln.id: parent for ln, parent in twin_labor}
    typed_labor = typed_labor + twin_labor
    for ln in [*model.estimate_lines, *(row for row, _ in typed_labor)]:
        # A quantity the estimator typed over the takeoff's (audit #34): the line prices at it, and keeps the takeoff
        # value beside it so the override is never mistaken for a measurement.
        key = line_key(ln)
        own = line_ov.get(key) or {}
        meta = line_meta[ln.id] = {"line_key": key, "takeoff_qty": None if ln.needs_qty else ln.qty,
                                   "flooring_type": str(ln.flooring_type or "")}
        if own.get("description"):
            meta["description"] = own["description"]
        if own.get("qty") is not None:
            # priced and printed as typed, to at most four decimals (owner, E2: markup.typed_qty), never on 2 decimals
            # a line that had no unit (a "needs quantity" line) is typed in the unit of the company item it is priced
            # from, else of its condition's own measure: "100" with no unit printed on the client breakdown (tester 3a)
            scope = scope_by_id.get(ln.scope_item_ref)
            unit = ln.unit or _typed_unit(ln, book, scope)
            if not unit and ln.recipe == "_needs_takeoff" and scope and scope.measure.source == "canvas":
                if legacy_units is None:
                    legacy_units = _legacy_schedule_units(model, record)
                unit = legacy_units.get(scope.id, "")
            ln = ln.model_copy(update={"qty": typed_qty(own["qty"]), "needs_qty": False, "unit": unit})
            meta["qty_override"] = meta["qty_typed"] = True
        elif ln.id in line_labor and (line_ov.get(line_labor[ln.id]) or {}).get("qty") is not None:
            meta["qty_typed"] = True   # the labor typed on a material line carries that line's typed quantity
        places = TYPED_QTY_PLACES if meta.get("qty_typed") else 2
        scope_now = scope_by_id.get(ln.scope_item_ref)
        # a count read off the schedule (or its tags on the plans) until something is counted: the line says so
        if not ln.needs_qty and not meta.get("qty_override") and scope_now is not None:
            import schedule_counts
            if src := schedule_counts.schedule_count_source(scope_now.measure):
                meta["qty_from"] = src
        if ln.role == "labor":
            texts = product_texts.get(ln.scope_item_ref, [])
            unchosen = ln.item == estimate_matching.CHOOSE_LABOR or (
                _norm(ln.item) == "install labor" and str(ln.flooring_type or "unknown") in ("", "unknown")
                and not getattr(scope_now, "trade", "") and not getattr(ln, "cost_item_ref", "") and not getattr(ln, "productivity_ref", ""))
            meta["unchosen_labor"] = unchosen
            if not unchosen:
                issue = estimate_matching.labor_conflict(ln.item, texts)
                if issue:
                    meta["match_issue"] = issue
                # The flooring-type sentence ("the condition's type is not set") means nothing on another trade's
                # condition, or on a labor row whose build-up names its own item: the match reason says where it came from.
                if not (getattr(scope_now, "trade", "") or getattr(ln, "cost_item_ref", "") or getattr(ln, "productivity_ref", "")):
                    meta["item_reason"] = estimate_matching.labor_item_reason(ln.item, str(ln.flooring_type or ""), texts)
        qty = None if ln.needs_qty else ln.qty
        # A typed material quote (per-project override) — resolved BEFORE
        # the price-TBD short-circuit below. The headline use case is exactly a line
        # whose finish has no feed price yet: an explicit override clears its TBD
        # status and prices it (matched_by "override").
        # Trim, transitions and other materials use the same quoted-price map.
        # Labor remains isolated in labor_rate_overrides.
        finish_override = None
        if ln.role != "labor":      # a typed $0.00 is a price: `is None`, never truthiness
            finish_override = finish_ov.get(scoped_price_key(ln.finish_tag, _price_label(ln))) if ln.finish_tag else None
            if finish_override is None:
                finish_override = finish_ov.get(_norm(_price_label(ln)))
        if finish_override is None and ln.role == "finish":
            finish_override = price_sources.condition_override(ln, model)[1]   # stated for its condition
        price, matched, info = price_sources.resolve(ln, model, pricing, book, materials, scope_by_id, products_by_id)
        info["cost_category"] = _known_category(info.get("cost_category"), ln.role)
        if ln.id in line_labor:
            # the labor typed on a takeoff material line (line_labor_rows): labor, whatever the material's item is filed as
            info["cost_category"] = "labor"
            meta["labor_of"] = line_labor[ln.id]
        elif ln.id in twin_of:
            meta["labor_twin_of"] = twin_of[ln.id]   # the material line's labor, from its Library item's twin
        policy = package_cost_policy.for_line(ln, scope_by_id, current_packages, info["cost_category"])
        info.update(policy)
        by_others = policy.get("by_others", False)
        responsibility_pending = policy.get("responsibility_pending", False)
        if own.get("by_others") and not (by_others or responsibility_pending):
            # left out of the bid as work by others, on this line alone (estimating_edits lines_by_others): no price, in no
            # total or order, and the proposal lists it under Exclusions (proposal_export.left_out_exclusions)
            by_others = True
            info.update(by_others=True, left_out=True)
        unassigned = not (by_others or responsibility_pending) and is_unassigned_tag(ln.finish_tag)
        if unassigned:
            # floor carried under UNASSIGNED FLOOR has no finish yet: the proposal never prints it and readiness blocks it,
            # so it is in no total either (live test 2026-12-15, item 33: $9.1k of the bid total was unassigned floor the
            # proposal said it never carried). Shown with its quantity; priced once it is assigned to its finish.
            by_others = True
            info.update(unassigned=True)
        package_owner_material = policy.get("package_material_by_owner", False)
        chosen = (getattr(model, "labor_bindings", {}) or {}).get(ln.id) if ln.role == "labor" else None
        if matched == "productivity" and chosen and chosen.get("productivity_id"):
            # the estimator chose this line's labor item: that settles a contradicted or unset one (audit #32)
            row = (book.get("productivity") or {}).get(chosen["productivity_id"]) or {}
            line_meta[ln.id].pop("match_issue", None)
            line_meta[ln.id]["unchosen_labor"] = False
            line_meta[ln.id]["item_reason"] = f"Labor item chosen for this line: “{row.get('name') or row.get('labor_label') or 'production rate'}”"
        if matched == "override" and not responsibility_pending:
            # What clearing the typed price returns to (audit #65: "Revert to library price $X?"), never applied here.
            if bare_model is None:
                bare_model = model.model_copy(update={"labor_rate_overrides": {}, "finish_price_overrides": {}})
            fallback, fallback_how, _ = price_sources.resolve(ln, bare_model, pricing, book, materials, scope_by_id, products_by_id)
            line_meta[ln.id]["library_price"] = fallback
            line_meta[ln.id]["library_source"] = estimate_matching.match_reason({"matched_by": fallback_how, "item": ln.item})
        if responsibility_pending:
            price, matched = None, "scope_unresolved"
        elif line_meta[ln.id].get("unchosen_labor") and matched in ("stub", "unmatched", "feed_unit_mismatch"):
            # Never a guessed labor item (audit #32): a placeholder or the general install row prices nothing until the
            # estimator chooses a production rate or types a rate for it.
            price, matched = None, "choose_item"
        hit = installed.get(_installed_key(ln))
        if hit and not (by_others or responsibility_pending):
            # The installed method: the finish line prices at the installed unit price (labor and material in one sell
            # price), the scope's labor and supporting rows are included in it. Kept out of the cost buckets and the
            # labor/material markups; marked up and taxed only by the installed settings (_with_installed).
            finish_line, unit = hit
            if ln.id == finish_line:
                if unit is None: info["rate_issue"] = "Purchase unit changed; enter an installed price for the new unit."
                ext_raw = line_amount(qty, unit, places) if qty is not None and unit is not None else None
                if ext_raw is None:
                    unpriced += 1
                else:
                    installed_raw = round(installed_raw + ext_raw, 2)
                    installed_lines.append({"id": ln.id, "cost": ext_raw})
                    by_finish[ln.finish_tag] = round(by_finish.get(ln.finish_tag, 0.0) + ext_raw, 2)
                lines.append({"id": ln.id, "scope_item_ref": ln.scope_item_ref, "finish_tag": ln.finish_tag,
                              "item": ln.item, "role": ln.role, "unit": ln.unit, "qty": qty, "unit_price": unit,
                              "extended": round(ext_raw, 2) if ext_raw is not None else None, "matched_by": "installed",
                              "needs_qty": ln.needs_qty, "price_tbd": False, "by_owner": False, "installed": True,
                              **info, **_qty_context(ln, scope_by_id.get(ln.scope_item_ref))})
            else:
                lines.append({"id": ln.id, "scope_item_ref": ln.scope_item_ref, "finish_tag": ln.finish_tag,
                              "item": ln.item, "role": ln.role, "unit": ln.unit, "qty": qty, "unit_price": 0.0,
                              "extended": 0.0, "matched_by": "installed_included", "needs_qty": False,
                              "price_tbd": False, "by_owner": False, "installed": True,
                              "note": "included in the installed price", **info,
                              **_qty_context(ln, scope_by_id.get(ln.scope_item_ref))})
            continue
        if matched in ("costbook_ref", "project_material"):
            finish_override = price
        # The Estimate tab keys an override by the row the estimator clicked (its own label);
        # an attic-stock row prices under its parent's label, so it falls back to the
        # parent's override when it has none of its own.
        info["cost_code"] = (model.cost_code_overrides.get(ln.id) or model.cost_code_overrides.get(_norm(ln.item))
                             or model.cost_code_overrides.get(_norm(_price_label(ln))) or info["cost_code"])
        new_categories = new_categories or info["cost_category"] != ("labor" if ln.role == "labor" else "material")
        # Price-TBD applies ONLY to the finish line — the one price that genuinely
        # depends on the unanswered selection. Labor and sundries price off the company's
        # own rate card whatever the architect eventually picks, so an open RFI
        # must not zero them (an RFI is never a hold on the
        # rest of the work). The finish line shows its quantity, joins no price,
        # and stays out of the total until a rep quote / selection / resolve.
        if ln.role == "finish" and getattr(ln, "price_tbd", False) and finish_override is None and not (by_others or responsibility_pending or package_owner_material):
            tbd += 1
            lines.append({
                "id": ln.id, "scope_item_ref": ln.scope_item_ref, "finish_tag": ln.finish_tag,
                "item": ln.item, "role": ln.role, "unit": ln.unit, "qty": qty,
                "unit_price": None, "extended": None, "matched_by": "tbd",
                "needs_qty": ln.needs_qty, "price_tbd": True,
                **info, **_qty_context(ln, scope_by_id.get(ln.scope_item_ref)),
            })
            continue
        # Owner-furnished (OFCI), or a labor-only bid: the owner supplies this material.
        # Carry the install quantity so LABOR still counts, but its material cost never
        # enters the bid (and it's dropped from the PO in po.build_pos). Labor lines
        # always count — never "by owner". This keys on the ROLE, never on the cost
        # category: a sundry whose library item sits under "other" or "equipment" is still
        # material the owner supplies on a labor-only bid (same rule as before v2).
        by_owner = not (by_others or responsibility_pending) and ln.role != "labor" and (labor_only or bool(getattr(ln, "owner_furnished", False)) or package_owner_material)
        # the line's cost as the grid prints it: printed quantity × printed unit cost, to the cent (markup.line_amount)
        ext_raw, exact = line_cost(qty, price, places) if (qty is not None and price is not None) else (None, None)
        ext = ext_raw
        if ext is None and not ln.needs_qty and not (by_owner or by_others):
            unpriced += 1
        if ext is not None and not (by_owner or by_others):
            grand = round(grand + ext, 2)
            by_finish[ln.finish_tag] = round(by_finish.get(ln.finish_tag, 0.0) + ext, 2)
            by_role[ln.role] = round(by_role.get(ln.role, 0.0) + ext, 2)     # sums of printed line costs
            bucket(info, ext, ln.id, ln.role, exact)
            hours = info.get("hours")
            if hours is None and ln.role == "labor" and ln.unit == "hr":
                hours = qty
                info["hours"] = hours
            labor_hours += float(hours or 0)
            crew_days += float(info.get("crew_days") or 0)
            crew_hours += float(info.get("crew_hours") or 0)
            worker_hours += float(info.get("worker_hours") or (hours if ln.role == "labor" and ln.unit == "hr" else 0) or 0)
        lines.append({
            "id": ln.id, "scope_item_ref": ln.scope_item_ref, "finish_tag": ln.finish_tag,
            "item": ln.item, "role": ln.role, "unit": ln.unit, "qty": qty,
            "unit_price": None if by_owner or by_others else price,
            "extended": None if by_owner or by_others else ext,
            "matched_by": "unassigned" if unassigned else "by_others" if by_others else "by_owner" if by_owner else matched,
            "needs_qty": ln.needs_qty, "price_tbd": bool(policy and ln.role == "finish" and getattr(ln, "price_tbd", False) and finish_override is None), "by_owner": by_owner,
            **info, **_qty_context(ln, scope_by_id.get(ln.scope_item_ref)), **_coverage_context(ln),
        })
    # Stable scope totals are authoritative for condition summaries. Keep by_finish
    # as a legacy display grouping without using it to assign a condition's cost.
    for line in lines if scope_identity else []:
        scope = scope_by_id.get(line.get("scope_item_ref"))
        line["trade"] = (scope.trade or "flooring") if scope else ""
        line["work_package_id"] = getattr(scope, "work_package_id", "") if scope else ""
        if scope is None:
            continue
        subtotal = by_scope.setdefault(scope.id, {"finish_tag": scope.finish_tag,
            "trade": line["trade"], "work_package_id": line["work_package_id"], "cost": 0.0})
        if line.get("extended") is not None and not line.get("by_owner"):
            subtotal["cost"] = round(subtotal["cost"] + line["extended"], 2)
    # Costs no measure implies (model.addons — supervision, a deployment, the job
    # that is simply a pain to work). They price at the estimator's OWN typed rate
    # rather than joining the rate card, so they are appended here as real priced
    # lines and carried into the section totals: a labor add-on takes the labor
    # margin, a material one takes material margin, tax and freight. An add-on with
    # no rate yet still shows, unpriced, exactly like an unmatched line — a blank is
    # a question, never a zero.
    for a in (getattr(model, "addons", None) or []):
        name = (getattr(a, "name", "") or "").strip()
        if not name:
            continue
        if not item_in(a, scenario):
            continue    # priced in its alternate, never in this bid
        qty = getattr(a, "qty", None)
        formula = getattr(a, "qty_formula", "")
        formula_issue = ""
        followed = ""
        if getattr(a, "qty_from", ""):
            sid, _, field = a.qty_from.partition(":")
            scope = scope_by_id.get(sid)
            value = getattr(getattr(scope, "measure", None), field, None) if scope is not None and field else None
            if isinstance(value, (int, float)) and value >= 0:
                # The takeoff measures in its field's unit (sf / lf / ea / cy); the line may be priced in another unit of
                # the same kind (sy, sq, cy…). Convert, exactly as the add-line row does (frontend takeoffQtyInUnit) —
                # following the raw number would bill 264.46 SF as 264.46 SY (9×). Test 2026-11-21, ISSUE-20.
                conv = takeoff_qty_in_unit(float(value), _FIELD_UNIT.get(field, ""), getattr(a, "unit", "") or "")
                qty, followed = (conv if conv is not None else round(float(value), 2)), f"{scope.finish_tag} {field}"
            else:
                formula_issue = ("The takeoff quantity this line followed is gone; using the saved quantity."
                                 if qty not in (None, "") else "The takeoff quantity this line followed is gone.")
        if formula:
            import company_library
            env, notes = company_library.formula_inputs(model, live=True)
            try:
                calculated = company_library.eval_formula(formula, env, strict=True)
                if calculated >= 0:
                    qty = calculated
                else:
                    formula_issue = "Quantity formula returned a negative value; using the saved quantity. Review the formula."
            except (company_library.LibraryError, ValueError, TypeError, OverflowError):
                reason = company_library.formula_input_issue(formula, notes)
                formula_issue = ("Quantity formula could not be calculated"
                                 + (f" ({reason})" if reason else "") + "; using the saved quantity. Review the formula.")
            if formula_issue and qty in (None, ""):
                # No saved quantity to fall back on: unpriced, never an implied quantity of 1.
                formula_issue = formula_issue.replace("using the saved quantity", "no saved quantity, left unpriced")
        formula_unpriced = bool(formula_issue) and qty in (None, "")
        # a line typed with no quantity needs one (R10: a blank quantity became 1 and was priced); a lump sum is one
        no_qty = qty in (None, "") and not formula and not followed and \
            str(getattr(a, "unit", "") or "ls").strip().lower() not in ("ls", "lump sum", "lot")
        formula_unpriced = formula_unpriced or no_qty
        # a quantity typed on the line (not followed from the takeoff, not a formula's) is priced and printed as typed, to
        # at most four decimals, as a typed takeoff line's is (owner E2, markup.typed_qty)
        typed = qty not in (None, "") and not getattr(a, "qty_from", "") and not formula
        qty_n = 1.0 if qty in (None, "") else typed_qty(qty) if typed else float(qty)
        section = str(getattr(a, "section", "labor") or "labor").strip().lower()
        role = "labor" if section == "labor" else "sundry"
        category = _known_category(section, role)
        # A line picked from the library (e2e round 2, P1-4): its material is bought with the item's waste (the
        # quantity prices as qty × (1 + waste), to the hundredth, like a canvas line's purchase quantity) and its labor
        # follows as a sub-line on the net quantity, with the item's install hours. A typed line has none of it.
        waste = float(getattr(a, "waste_pct", 0) or 0) if category != "labor" else 0.0
        parts = [("item", f"ADD-{a.id}", role, category, getattr(a, "unit_cost", None),
                  round(qty_n * (1 + waste), 2) if waste else qty_n, getattr(a, "hours_per_unit", None), getattr(a, "cost_item_ref", ""))]
        if getattr(a, "with_labor", False) and category != "labor":
            parts.append(("labor", f"ADD-{a.id}-labor", "labor", "labor", getattr(a, "labor_unit_cost", None), qty_n,
                          getattr(a, "labor_hours_per_unit", None), getattr(a, "labor_cost_item_ref", "")))
        for part, line_id, part_role, part_category, rate, part_qty, per_hour, item_ref in parts:
            # a library line's waste-bought quantity is computed (to the hundredth); its labor is on the typed net
            part_typed = typed and not (part == "item" and waste)
            ext_raw, exact = (line_cost(part_qty, float(rate), TYPED_QTY_PLACES if part_typed else 2)
                              if rate not in (None, "") and not formula_unpriced else (None, None))
            ext = ext_raw
            hours = None
            if part_category == "labor" and not formula_unpriced:
                hours = part_qty * float(per_hour) if per_hour not in (None, "") else (part_qty if a.unit == "hr" else None)
            info = {"cost_category": part_category,
                    "cost_code": model.cost_code_overrides.get(line_id) or model.cost_code_overrides.get(f"ADD-{a.id}") or model.cost_code_overrides.get(_norm(name), ""),
                    "taxable": True, "hours": hours}
            new_categories = new_categories or part_category not in ("labor", "material")
            if ext is not None:
                grand = round(grand + ext, 2)
                by_role[part_role] = round(by_role.get(part_role, 0.0) + ext, 2)
                bucket(info, ext, line_id, part_role, exact)
                labor_hours += float(info.get("hours") or 0)
                worker_hours += float(info.get("hours") or 0)
            else:
                unpriced += 1
            lines.append({
                "id": line_id, "scope_item_ref": None, "finish_tag": "",
                **({"work_package_id": a.work_package_id} if getattr(a, "work_package_id", "") else {}),
                "item": name, "role": part_role, "unit": getattr(a, "unit", "ls") or "ls",
                "qty": None if formula_unpriced else part_qty, "unit_price": rate, "extended": ext,
                "matched_by": "addon" if ext is not None else "addon_unpriced",
                "needs_qty": no_qty, "price_tbd": False, "addon": True, "addon_id": a.id, "addon_part": part,
                **({"code": a.code} if getattr(a, "code", "") else {}),
                **({"cost_item_ref": item_ref} if item_ref else {}),
                **({"waste_pct": waste, "base_qty": qty_n} if part == "item" and waste else {}),
                **({"qty_typed": True} if part_typed and not formula_unpriced else {}),
                **({"base_qty_typed": True} if typed and part == "item" and waste else {}),
                **({"hours_per_unit": float(per_hour)} if per_hour not in (None, "") and part_category == "labor" else {}),
                "note": (getattr(a, "note", "") or ""), **info,
                **({"formula_issue": formula_issue} if formula_issue else {}),
                **({"qty_from": a.qty_from, "qty_followed": followed} if followed else {}),
            })

    selected = {}
    for quote in model.subcontract_quotes:
        if quote.get("selected"):
            selected[quote["package"]] = quote
    packages = {str(quote.get("package") or "").strip() for quote in model.subcontract_quotes}
    packages.discard("")
    for package in sorted(packages - set(selected)):
        unpriced += 1
        new_categories = True
        lines.append({"id": "SUB-PENDING-" + hashlib.sha256(package.encode()).hexdigest()[:12],
                      "scope_item_ref": None, "finish_tag": "", "item": package, "role": "subcontract", "unit": "ls",
                      "qty": 1.0, "unit_price": None, "extended": None, "matched_by": "subcontract_unselected",
                      "needs_qty": False, "price_tbd": False, "cost_category": "subcontract",
                      "cost_code": model.cost_code_overrides.get(_norm(package), "")})
    for package, quote in selected.items():
        amount = cents(float(quote["amount"]))
        grand = round(grand + amount, 2)
        by_role["subcontract"] = round(by_role.get("subcontract", 0.0) + amount, 2)
        info = {"cost_category": "subcontract", "cost_code": model.cost_code_overrides.get(f"SUB-{quote['id']}") or model.cost_code_overrides.get(_norm(package)) or quote.get("cost_code", ""), "taxable": quote.get("taxable", True)}
        bucket(info, amount, f"SUB-{quote['id']}", "subcontract")
        lines.append({"id": f"SUB-{quote['id']}", "scope_item_ref": None, "finish_tag": "", "item": package,
                      "role": "subcontract", "unit": "ls", "qty": 1.0, "unit_price": amount, "extended": round(amount, 2),
                      "matched_by": "subcontract_quote", "vendor": quote.get("vendor", ""), "needs_qty": False,
                      "price_tbd": False, **info})
    # A typed quantity is stored against the row as it is bought (line_key carries the purchase calculation). When a pack
    # or purchase unit changes the row's key (canvas Purchase setup, a carton size), the figure stops counting; say so on
    # the row instead of letting the takeoff quantity quietly replace it.
    live_keys = {meta["line_key"] for meta in line_meta.values()}
    for key, own in line_ov.items():
        if own.get("qty") is None or key in live_keys:
            continue
        base = key.split("::purchase:")[0]
        for line_id, meta in line_meta.items():
            if meta["line_key"].split("::purchase:")[0] == base:
                meta["qty_issue"] = (f"You typed a quantity of {float(own['qty']):g}, but this row is now bought a different way, "
                                     "so the takeoff quantity is used. Type your quantity again for the new pack.")
    _annotate_lines(model, lines, line_meta, book)
    totals = _legacy_rollup(model, by_role, grand, alternates=alternates, lines=cost_lines)
    generated_travel = totals["travel_cost"]
    advanced = bool(model.markup_stack or model.profit_pct or model.escalation_pct or model.tax_jurisdiction
                    or new_categories or selected or model.equipment_margin_pct or model.subcontract_margin_pct
                    or any(l.get("taxable") is False and l.get("extended") is not None for l in lines))
    if advanced:
        from markup import default_stack
        totals = _stack_rollup(model, category_costs, model.markup_stack or default_stack(model, book),
                               alternates=alternates, legacy=totals, taxable=taxable_costs, lines=cost_lines)
    if installed:
        totals = _with_installed(totals, installed_raw, alternates=alternates, model=model, lines=installed_lines)
    # each priced line's selling price, as the client document prints it (sections are the sums of these)
    sells = totals.pop("line_sells", None) or {}
    for line in lines:
        if line["id"] in sells:
            line["sell"] = sells[line["id"]]
    if generated_travel:
        by_cost_code["Unassigned"] = by_cost_code.get("Unassigned", 0) + generated_travel
    totals.update(labor_hours=round(labor_hours, 4), crew_days=round(crew_days, 4),
                  **({"crew_hours": round(crew_hours, 4), "worker_hours": round(worker_hours, 4)}
                     if crew_hours or worker_hours or any("crew_hours" in line for line in lines) else {}),
                  by_category={cat: round(value + (generated_travel if cat == "travel" else 0), 2) for cat, value in category_costs.items()},
                  by_cost_code={code: round(value, 2) for code, value in by_cost_code.items()},
                  profit_pct=model.profit_pct, escalation_pct=model.escalation_pct,
                  equipment_margin_pct=model.equipment_margin_pct, subcontract_margin_pct=model.subcontract_margin_pct,
                  pricing_engine="stack" if advanced else "legacy")
    stub_lines = sum(1 for line in lines if line["matched_by"] == "stub")
    note = pricing.get("note", "")
    if pricing.get("stub") and not stub_lines and lines:
        # the sample list is the source but no line used its $1.00: every line is priced from the company library or the
        # project's own rates, so the placeholder warning would be false — in the estimate and in every record sealed from
        # it (an addendum's estimate baseline, a frozen bid; verify-b H06-15). The flags keep their contract:
        # ``stub`` = the source is the sample list, ``stub_lines`` = how many lines used it.
        note = UNUSED_SAMPLE_NOTE
    return {
        "pricing_method": method,
        "source": pricing.get("source"), "stub": bool(pricing.get("stub")),
        "stub_lines": stub_lines,
        # Every line still at the $1.00 placeholder, hidden supporting rows included, and whether it carries money into
        # the total (audit #30: the estimate names them instead of a bare count that outlived the visible rows).
        "placeholder_lines": [{"id": line["id"], "item": line["item"], "finish_tag": line.get("finish_tag") or "",
                               "in_total": line.get("extended") is not None}
                              for line in lines if line["matched_by"] == "stub"],
        "costbook_revision": costbook.revision(book),
        "currency": model.currency or pricing.get("currency", "USD"), "note": note,
        "legacy_markup_stack": LEGACY_STACK(model),
        "default_markup_stack": default_stack(model, book),
        "lines": lines,
        "totals": {
            **totals, "by_finish": by_finish, **({"by_scope": by_scope} if scope_identity else {}), "by_role": by_role,
            "unpriced": unpriced, "tbd": tbd, "line_count": len(lines), "labor_only": labor_only,
        },
        "alternates": _alternates(model, pricing) if alternates and has_alternates(model) else [],
        **({"library_unavailable": book["library_unavailable"]} if book.get("library_unavailable") else {}),
    }


LINE_LABOR_SUFFIX = "-LAB"


def line_labor_rows(model) -> list[tuple]:
    """The labor typed on a takeoff material line (live test 2026-12-14: labor per unit could not be entered on a takeoff
    material line). A material line of a condition that has no labor line of its own takes its labor as a labor rate scoped to
    its condition and named for it — labor_rate_overrides["fl-1 :: fl-1 field material"], the key the estimate grid's
    labor cell writes (scoped_price_key). For each such rate the estimate carries a labor line beside the material: the
    same item, condition and unit, at the material's quantity (or the quantity typed over it), priced at that rate like
    any typed labor rate. Clearing the rate removes the line. Nothing is stored but the rate.
    → [(labor EstimateLine, the material line's line_key)]"""
    rates = getattr(model, "labor_rate_overrides", {}) or {}
    if not rates:
        return []
    lines = list(getattr(model, "estimate_lines", None) or [])
    own_labor = {ln.scope_item_ref for ln in lines if ln.role == "labor"}   # a condition with labor of its own keeps it
    overrides = getattr(model, "line_overrides", {}) or {}
    out = []
    for ln in lines:
        if ln.role == "labor" or not ln.finish_tag or not ln.scope_item_ref:
            continue
        if scoped_price_key(ln.finish_tag, _price_label(ln)) not in rates or ln.scope_item_ref in own_labor:
            continue
        typed = (overrides.get(line_key(ln)) or {}).get("qty")
        from markup import typed_qty
        qty = typed_qty(typed) if typed is not None else ln.qty
        out.append((ln.model_copy(update={
            "id": f"{ln.id}{LINE_LABOR_SUFFIX}", "role": "labor", "cost_category": "labor", "cost_item_ref": "",
            "productivity_ref": "", "hours": None, "purchase_calculation": None, "purchase_pack_coverage": None,
            "purchase_original_unit": "", "coverage": None, "waste_pct": 0.0, "base_qty": None, "qty": qty,
            "needs_qty": ln.needs_qty and typed is None, "sundry": False, "owner_furnished": False, "price_tbd": False,
            "rationale": "Labor typed on the material line."}), line_key(ln)))
    return out


TWIN_LABOR_SUFFIX = "-TWN"


def _hours(item) -> float | None:
    try:
        per = float(item.get("hours_per_unit"))
    except (TypeError, ValueError):
        return None
    return per if per > 0 else None


def twin_labor_rows(model, book: dict, typed_parents: set | None = None) -> list[tuple]:
    """The labor of a takeoff material line priced from a Library item whose labor twin (condition_library's exact twin:
    same code, else same name) carries install hours, when the line's condition has no labor line of its own. A price
    book's hours become that twin (library_drop.with_labor_twins); a condition made from the item before the twin existed,
    or with no labor row, read "Add labor" at $0.00 beside 1.5 h/EA the Library holds (tester 2026-12-15). The estimate
    carries the twin as the line's labor, priced exactly as the twin is: hours x its labor class's rate once one is chosen,
    else unpriced and saying so (the company's setup rate is offered, never applied by itself, readiness.labor_offer).
    Same item, condition and unit as the material, at its net quantity (before waste). A material bought in another unit
    (cartons of a coverage) is left alone: its quantity is not the twin's. → [(labor EstimateLine, the material's line_key)]"""
    items = book.get("items") or {}
    if not any(i.get("category") == "labor" and _hours(i) for i in items.values()):
        return []
    import condition_library
    listed = list(items.values())
    lines = list(getattr(model, "estimate_lines", None) or [])
    own_labor = {ln.scope_item_ref for ln in lines if ln.role == "labor"}
    typed_parents = typed_parents or set()
    out, seen = [], set()
    for ln in lines:
        if ln.role == "labor" or not ln.scope_item_ref or ln.scope_item_ref in own_labor or not getattr(ln, "cost_item_ref", ""):
            continue
        if line_key(ln) in typed_parents or ln.purchase_calculation or ln.coverage:
            continue
        item = items.get(ln.cost_item_ref)
        if not item or item.get("category") == "labor":
            continue
        twin = condition_library._exact_labor_twin(item, listed)
        if not twin or not _hours(twin) or _norm(twin.get("unit") or "") != _norm(ln.unit or ""):
            continue
        if (ln.scope_item_ref, twin["id"]) in seen:
            continue
        seen.add((ln.scope_item_ref, twin["id"]))
        qty = ln.base_qty if ln.base_qty is not None else ln.qty
        out.append((ln.model_copy(update={
            "id": f"{ln.id}{TWIN_LABOR_SUFFIX}", "role": "labor", "cost_category": "labor", "cost_item_ref": twin["id"],
            "item": twin.get("name") or ln.item, "productivity_ref": "", "hours": None, "purchase_calculation": None,
            "purchase_pack_coverage": None, "purchase_original_unit": "", "coverage": None, "waste_pct": 0.0,
            "base_qty": None, "qty": qty, "sundry": False, "owner_furnished": False, "price_tbd": False,
            "rationale": "The Library item's labor twin (its install hours)."}), line_key(ln)))
    return out


# a condition's own measure, in the order it is bought by: a volume's cubic yards, an area's (or a wall's) square feet,
# a run's length, a count (takeoff.emit_measured reads a measure the same way)
_TYPED_UNITS = (("volume_cy", "cy"), ("area_sf", "sf"), ("wall_sf", "sf"), ("perimeter_lf", "lf"), ("count", "ea"))


def _legacy_schedule_units(model, record) -> dict[str, str]:
    """Read old draft units once per estimate, without committing the drawing or
    editing the saved model. Only an exact and unambiguous scope match qualifies."""
    from modules.estimator_guide import pipeline
    from schedule_counts import condition_schedule_unit
    if not record or pipeline.bid_is_locked(record) or not model.project_id:
        return {}
    import main
    from fastapi import HTTPException
    try:
        conditions = main._read_annotations(model.project_id).get("conditions") or []
    except (HTTPException, OSError, ValueError):
        return {}  # an unavailable drawing cannot supply a unit
    by_key = {}
    for item in model.scope_items:
        key = (item.work_package_id, item.trade, item.finish_tag.strip().upper())
        by_key.setdefault(key, []).append(item.id)
    choices = {}
    for c in conditions:
        if not isinstance(c, dict) or c.get("not_priced") or not c.get("finish_tag"):
            continue
        key = (str(c.get("work_package_id") or ""), str(c.get("trade") or "").strip().lower(),
               str(c["finish_tag"]).strip().upper())
        ids = by_key.get(key, ())
        if len(ids) != 1 or (c.get("scope_item_id") and c["scope_item_id"] != ids[0]):
            continue
        choices.setdefault(ids[0], set()).add(condition_schedule_unit(c))
    return {sid: next(iter(units)) for sid, units in choices.items() if len(units) == 1}


def _typed_unit(ln, book, scope) -> str:
    """The unit of a quantity typed on a line that has none: the company item it is priced from, else its condition's
    measure. Blank when neither says (never a guess)."""
    item = ((book or {}).get("items") or {}).get(getattr(ln, "cost_item_ref", "") or "") or {}
    if str(item.get("unit") or "").strip():
        return str(item["unit"]).strip()
    m = getattr(scope, "measure", None)
    for field, unit in _TYPED_UNITS:
        try:
            if float(getattr(m, field, 0) or 0) > 0:
                return unit
        except (TypeError, ValueError):
            continue
    return getattr(m, "canvas_unit", "") if ln.recipe == "_needs_takeoff" else ""


def line_key(ln) -> str:
    """Stable edit identity, including explicitly quoted quantity transforms.

    Same-labelled SKU or partial-treatment rows must not share quantity overrides
    or reviews. Legacy rows retain their existing keys; measurement changes retain
    quoted-row identity. Changing the quote's calculation requires a fresh review.
    """
    key = f"{getattr(ln, 'scope_item_ref', '') or ''}::{_norm(getattr(ln, 'item', ''))}::{getattr(ln, 'role', '') or ''}"
    calc = getattr(ln, "purchase_calculation", None)
    if calc:
        profile = calc.model_dump(mode="json") if hasattr(calc, "model_dump") else dict(calc)
        # Editing the citation alone does not create a different material line.
        profile.pop("source_ref", None)
        profile.pop("original_unit", None)
        digest = hashlib.sha256(json.dumps(profile, sort_keys=True, separators=(",", ":")).encode()).hexdigest()[:20]
        key += f"::purchase:{digest}"
    return key


def review_signature(line: dict) -> str:
    """What a reviewed mark vouches for: the item, quantity, unit and unit price the estimator looked at. A later
    change to any of them reopens the line (it reads "changed since review")."""
    def num(v):
        return "" if v is None else f"{float(v):.4f}"
    return f"{line.get('item') or ''}|{num(line.get('qty'))}|{line.get('unit') or ''}|{num(line.get('unit_price'))}"


def _annotate_lines(model, lines: list[dict], line_meta: dict, book: dict) -> None:
    """Add, in place, what the estimate grid shows beside each line: the matched item and why (audit #32), the
    estimator's quantity override and description (#34) and the reviewed mark (#67). Never changes a price."""
    import estimate_matching
    reviews = getattr(model, "line_reviews", {}) or {}
    items = book.get("items") or {}
    for line in lines:
        meta = line_meta.get(line["id"]) or {}
        key = meta.get("line_key") or (line["id"] if line.get("addon") or str(line["id"]).startswith("SUB") else "")
        if key:
            line["line_key"] = key
        if meta:
            line["takeoff_qty"] = meta.get("takeoff_qty")
            if "library_price" in meta:
                line["library_price"] = meta["library_price"]
            for field in ("qty_override", "qty_typed", "qty_from", "description", "match_issue", "item_reason", "library_source", "qty_issue", "labor_of", "labor_twin_of"):
                if meta.get(field):
                    line[field] = meta[field]
        elif key and line.get("addon"):
            # an add-on's "Description on the proposal" is saved like a takeoff line's, under its own key (ADD-<id>); it
            # was never read back, so the field came back empty (tester W5)
            text = ((getattr(model, "line_overrides", {}) or {}).get(key) or {}).get("description")
            if text:
                line["description"] = text
        cost_item = items.get(line.get("cost_item_ref") or "") or {}
        reason = estimate_matching.match_reason(line, cost_item_name=cost_item.get("name", ""),
                                                flooring_type=meta.get("flooring_type", ""))
        if reason:
            line["match_reason"] = reason
        if key:
            line["review_sig"] = review_signature(line)
        review = reviews.get(key) if key else None
        if review:
            line["review"] = {"by": review.get("by", ""), "at": review.get("at", ""),
                              "current": review.get("sig") == review_signature(line)}


PRICING_METHODS = ("separate", "installed")


ROUNDING_METHODS = ("per_line", "sheet", "sheet_rows")
TAX_BASES = ("sell", "cost", "cost_marked_up")


def tax_basis(model) -> str:
    """What this estimate's sales tax is figured on: the project's own choice, else the company setting
    (settings.tax_basis), else "sell" (the marked-up material price)."""
    own = str(getattr(model, "tax_basis", "") or "").strip().lower()
    if own in TAX_BASES:
        return own
    try:
        import settings as _settings
        company = str(_settings.get_settings().get("tax_basis") or "").strip().lower()
    except Exception:  # noqa: BLE001 - an unreadable setting taxes the default way
        company = ""
    return company if company in TAX_BASES else "sell"


def rounding_method(model) -> str:
    """How this estimate rounds money: the project's own choice, else the company setting (settings.rounding_method),
    else "per_line". "sheet" is the company bid sheet's way (Spline's engine): quantity x unit cost carried unrounded
    through freight, tax, margins and the total, and each reported figure rounded once."""
    own = str(getattr(model, "rounding_method", "") or "").strip().lower()
    if own in ROUNDING_METHODS:
        return own
    try:
        import settings as _settings
        company = str(_settings.get_settings().get("rounding_method") or "").strip().lower()
    except Exception:  # noqa: BLE001 - an unreadable setting rounds the default way
        company = ""
    return company if company in ROUNDING_METHODS else "per_line"


def pricing_method(model) -> str:
    """How this estimate prices a unit of work: the project's own choice, else the company setting (settings.py
    pricing_method), else "separate" (material cost + labor rate, each marked up)."""
    own = str(getattr(model, "pricing_method", "") or "").strip().lower()
    if own in PRICING_METHODS:
        return own
    try:
        import settings as _settings
        company = str(_settings.get_settings().get("pricing_method") or "").strip().lower()
    except Exception:  # noqa: BLE001 - an unreadable setting prices the default way
        company = ""
    return company if company in PRICING_METHODS else "separate"


def _installed_key(ln) -> str:
    return ln.scope_item_ref or ("tag:" + _norm(ln.finish_tag))


def _installed_scopes(model) -> dict:
    """{scope key: (finish line id, installed unit price)} for the scopes whose finish line has an installed price
    (model.installed_prices, keyed by the finish line's own label like finish_price_overrides)."""
    prices = getattr(model, "installed_prices", {}) or {}
    out = {}
    if not prices:
        return out
    for ln in model.estimate_lines:
        if ln.role != "finish":
            continue
        unit = prices.get(_norm(_price_label(ln)))
        if unit is not None and _installed_key(ln) not in out:
            from price_sources import _unit_factor
            stored = model.price_override_units.get("installed:" + _norm(_price_label(ln)))
            previous = getattr(ln, "purchase_original_unit", "")
            factor = _unit_factor(stored, ln.unit) if stored else (None if previous and _norm(previous) != _norm(ln.unit) else 1)
            out[_installed_key(ln)] = (ln.id, float(unit) * factor if factor is not None else None)
    return out


def _with_installed(totals: dict, installed_raw: float, *, alternates: bool, model, lines=None) -> dict:
    """The bid with the installed-priced work added: the installed sell (the price, or the price at the company's
    installed margin) and its own tax (installed_tax_pct; 0 = the price includes it), into cost and the bid total.
    Rounding to the estimate's round_to is redone on the new total, as on the base."""
    import settings as _settings
    cs = _settings.get_settings()
    margin = max(0.0, min(95.0, float(cs.get("installed_margin_pct") or 0.0)))
    tax_rate = max(0.0, min(100.0, float(cs.get("installed_tax_pct") or 0.0)))
    from markup import line_sell, margin_pct, pct_of, to_cents
    # each installed line sells at its cost ÷ (1 − the installed margin), to the cent; the installed work is their sum
    lines = lines if lines is not None else [{"id": None, "cost": installed_raw}]
    sold = {l["id"]: line_sell(l["cost"], (), (margin,)) for l in lines}
    bid_raw = sum(sold.values()) / 100
    tax_raw = pct_of(tax_rate, bid_raw)
    out = dict(totals)
    out["line_sells"] = {**(out.get("line_sells") or {}), **{k: v / 100 for k, v in sold.items() if k is not None}}
    base = to_cents(out.get("bid_total") or 0.0) - to_cents(out.get("rounding_adj") or 0.0)
    total = base + to_cents(bid_raw) + to_cents(tax_raw)
    round_to = to_cents(max(0.0, float(getattr(model, "round_to", 0.0) or 0.0)))
    rounding_adj = 0.0
    if alternates and round_to > 0 and total > 0:
        rounded = math.ceil(total / round_to - 1e-9) * round_to
        rounding_adj = (rounded - total) / 100
        total = rounded
    cost = round(float(out.get("cost") or 0.0) + installed_raw, 2)
    bid_total = total / 100
    out.update(installed_cost=round(installed_raw, 2), installed_bid=round(bid_raw, 2), installed_tax=round(tax_raw, 2),
               installed_margin_pct=margin, installed_tax_pct=tax_rate, rounding_adj=rounding_adj, cost=cost,
               bid_total=bid_total,
               blended_margin_pct=round((bid_total - cost) / bid_total * 100.0, 1) if bid_total else 0.0,
               margin_excl_tax_pct=margin_pct(bid_total - float(out.get("tax") or 0) - round(tax_raw, 2), cost))
    return out


def _known_category(value, role: str) -> str:
    """The pricing bucket for a line: its stated cost category when that is a real one
    (case-insensitive), else the role's default — labor for labor, material for everything
    else, exactly as the pre-v2 engine split them. A category typed into a build-up row,
    a hand-edited cost library or stored data must never crash the estimate."""
    from modules.estimator_guide.model import normalize_cost_category
    return normalize_cost_category(value) or ("labor" if role == "labor" else "material")


def _legacy_rollup(model, by_role: dict, grand: float, *, alternates: bool = True, lines=None) -> dict:
    # Bid math — a transparent overlay on the cost roll-up. `extended` on each line
    # stays at COST; the dollars here are runtime-only, never persisted. We price the
    # way the company bid sheet does (NOT a flat markup):
    #   * gross margin, applied SEPARATELY to labor and material: bid = cost / (1 - m)
    #   * materials handling rides inside the material cost, is marked up and taxed with it
    #   * sales tax on the marked-up MATERIAL bid (not on labor or travel)
    #   * travel (trailer/fuel/lodging) carried at cost
    # Each line sells at its own cost marked up, to the cent; Labor and Materials are the sums of their lines; tax,
    # overhead, contingency and bond are each their rate × the printed figure they are taken of (markup.rollup).
    from markup import LEGACY_STACK as legacy_stack, rollup
    labor_margin = float(getattr(model, "labor_margin_pct", getattr(model, "margin_pct", 30.0)))
    material_margin = float(getattr(model, "material_margin_pct", getattr(model, "margin_pct", 30.0)))
    tax_rate = max(0.0, float(getattr(model, "tax_rate_pct", 6.0)))
    freight_rate = max(0.0, float(getattr(model, "freight_rate_pct", 2.0)))

    # Travel — carried at cost. Rate assumptions come from company settings (set
    # once, editable, never hardcoded); per-job inputs come off model.travel.
    #   mileage = one_way × 2 × deployments × $/mi   (round trips)
    #   lodging = ceil(crew / guys_per_room) × days × room_rate × (1 + tax)
    #             but only when one_way distance ≥ the lodging threshold.
    import settings as _settings
    cs = _settings.get_settings()
    tv = getattr(model, "travel", None)

    one_way = float(getattr(tv, "one_way_miles", 0.0) or 0.0) if tv is not None else 0.0
    deployments = float(getattr(tv, "deployments", 1) or 0.0) if tv is not None else 0.0
    mileage_rate = max(0.0, float(cs.get("mileage_rate", 1.5)))
    rt_miles = one_way * 2.0 * deployments
    if rt_miles == 0 and tv is not None and float(getattr(tv, "miles", 0.0) or 0.0) > 0:
        rt_miles = float(tv.miles)  # legacy fallback for old saved models
    mileage_cost = round(rt_miles * mileage_rate, 2)

    crew = float(getattr(tv, "crew", 0) or 0.0) if tv is not None else 0.0
    days = float(getattr(tv, "days", 0.0) or 0.0) if tv is not None else 0.0
    guys_per_room = max(1.0, float(cs.get("guys_per_room", 2)))
    threshold = max(0.0, float(cs.get("lodging_threshold_mi", 120.0)))
    room_rate = max(0.0, float(cs.get("room_rate", 0.0)))
    room_tax = max(0.0, float(cs.get("room_tax_pct", 0.0)))
    lodging_applies = one_way >= threshold and crew > 0 and days > 0 and room_rate > 0
    rooms = int(math.ceil(crew / guys_per_room)) if lodging_applies else 0
    room_night = round(room_rate * (1.0 + room_tax / 100.0), 2)
    lodging_cost = round(rooms * days * room_night, 2) if lodging_applies else 0.0

    travel_cost = round(mileage_cost + lodging_cost, 2)

    # THE BID SHEET IS THE FORM. Its material
    # rows are Ext = ((C × freight) + C) × D, so freight rides INSIDE Hard Material Cost, is
    # marked up with it and taxed with it — not a separate pass-through line. The rest:
    #   Hard Material Bid = Σ material lines × (1 + handling) ÷ (1 − margin)   Tax = Hard Material Bid × rate
    #   Material Bid = Hard Material Bid + Travel        Bid Total = Labor Bid + Material Bid + Tax (+ markups)
    # Estimate-template markups (company_library.py) — all 0 unless a company template set
    # them, so a model that never had one prices exactly as before. Overhead and contingency
    # are carried on DIRECT cost (labor + material incl. handling); bond prices the bid it
    # guarantees, so it is a % of everything before it. None of them is margined or taxed.
    def _pct(name: str) -> float:
        return max(0.0, min(100.0, float(getattr(model, name, 0.0) or 0.0)))
    clamp = {"freight": min(100.0, freight_rate), "labor_margin": max(0.0, min(95.0, labor_margin)),
             "material_margin": max(0.0, min(95.0, material_margin)), "tax": min(100.0, tax_rate),
             "overhead": _pct("overhead_pct"), "contingency": _pct("contingency_pct"), "bond": _pct("bond_pct")}
    stack = [{**step, "rate_pct": clamp[step["id"]]} if step["id"] in clamp
             else {**step, "round_to": max(0.0, float(getattr(model, "round_to", 0.0) or 0.0))} for step in legacy_stack(model)]
    if lines is None:
        labor = by_role.get("labor", 0.0)
        lines = [{"id": None, "category": "labor", "cost": labor}, {"id": None, "category": "material", "cost": grand - labor}]
    else:
        # the sheet's two sections: labor, and everything else as material
        lines = [{**l, "category": "labor" if l.get("role") == "labor" else "material"} for l in lines]
    # Rounding is a presentation of the BASE bid only. The alternate pricer calls this with
    # alternates=False on both sides of its subtraction, so an alternate stays the exact
    # difference instead of the gap between two rounded numbers.
    out = rollup(model, {}, {"travel_cost": travel_cost}, stack, alternates=alternates, lines=lines)
    return {
        "labor_cost": out["labor_cost"], "material_cost": out["material_cost"], "hard_material_cost": out["hard_material_cost"],
        "travel_cost": travel_cost,
        "travel_mileage_cost": mileage_cost, "travel_lodging_cost": lodging_cost,
        "travel_rt_miles": round(rt_miles, 1), "travel_rooms": rooms,
        "travel_lodging_applies": lodging_applies, "travel_room_night": room_night,
        "labor_margin_pct": labor_margin, "material_margin_pct": material_margin,
        "labor_bid": out["labor_bid"], "hard_material_bid": out["hard_material_bid"], "material_bid": out["material_bid"],
        "tax_rate_pct": tax_rate, "tax": out["tax"], **({"tax_in_cost": out["tax_in_cost"]} if out.get("tax_in_cost") else {}), "freight_rate_pct": freight_rate, "freight": out["freight"],
        "overhead_pct": round(_pct("overhead_pct"), 4), "overhead": out["overhead"],
        "contingency_pct": round(_pct("contingency_pct"), 4), "contingency": out["contingency"],
        "bond_pct": round(_pct("bond_pct"), 4), "bond": out["bond"],
        "round_to": max(0.0, float(getattr(model, "round_to", 0.0) or 0.0)), "rounding_adj": out["rounding_adj"],
        "cost": out["cost"], "bid_total": out["bid_total"], "blended_margin_pct": out["blended_margin_pct"], "margin_excl_tax_pct": out["margin_excl_tax_pct"],
        "lm_margin_pct": out["lm_margin_pct"],
        "line_sells": out["line_sells"], "rounding": out["rounding"],
    }


def _alternates(model, pricing: dict) -> list[dict]:
    from modules.estimator_guide.alternates import price_alternates
    return price_alternates(model, pricing)


def LEGACY_STACK(model):
    from markup import LEGACY_STACK as legacy_stack
    return legacy_stack(model)


def _stack_rollup(model, buckets, stack, *, alternates=True, legacy=None, taxable=None, lines=None):
    from markup import rollup
    if legacy is None:
        legacy = _legacy_rollup(model, {"labor": buckets.get("labor", 0)}, sum(buckets.values()), alternates=alternates)
    legacy = {k: v for k, v in legacy.items() if k not in ("line_sells", "rounding")}
    return rollup(model, buckets, legacy, stack, alternates=alternates, taxable=taxable, lines=lines)
