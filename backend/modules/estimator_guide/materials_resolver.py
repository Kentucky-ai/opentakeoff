"""Unified materials resolver — ONE backend answer to "what can this build-up row be?"

Serves GET /api/materials/for-category (main.py) for the condition Spec picker and
the per-category alternates dropdown (#61). Both consume the SAME resolution —
never fork it client-side. Response = two ordered sections:

  recommended — the company's preference ladder (sourcebook/ladders.yaml) for the
    flooring type + category, order preserved VERBATIM (first rung = the assembly
    default, the rest are the choose-one alternates). Categories no ladder covers
    (transition, trim, …) fall back to the Sourcebook products of that `kind`, so
    today's curated alternates keep working.
  catalog — the full vendor books (catalog.py: MSI + Schlüter) filtered to the
    families that fit the category/flooring, product_keys namespaced `cat:` so
    downstream joins always know the source. Discontinued items are dropped.

DOLLAR-FREE BY CONSTRUCTION: entries are built field-by-field from an allowlist,
so the catalog's price/currency/price-break-tier fields never leave this module —
prices join only at the estimate/PO layer from the gitignored feed. NO default
coverage is ever guessed: `coverage_verified` (True only when the entry carries
TDS-verified rate data — trowels/coverage/grout_defaults) is what gates
auto-quantity. Finish lines are 1:1 and need no rate; linear/piece goods count
off the catalog `size` spec; a spread-rate pick without a verified rate is a
spec, not a quantity — the row flags `needs coverage` and the estimator picks a
Sourcebook rung or enters the rate explicitly.
"""
from __future__ import annotations

import unicodedata

import catalog
from modules.estimator_guide import sourcebook

# Catalog vendor → key namespace slug (product_key = "cat:{slug}/…").
_VENDOR_SLUGS = {"schluter-systems": "schluter"}

# Schlüter's profile lines — the transition/trim selection the issue's motivating
# example asks for ("~8 Sourcebook profiles vs thousands in the catalog").
_SCHLUTER_PROFILES = ["BARA", "DECO", "DESIGNLINE", "DILEX", "ECK", "FINEC", "INDEC",
                      "JOLLY", "QUADEC", "RENO", "RONDEC", "SCHIENE", "SHOWERPROFILE",
                      "TREP", "VINPRO"]

# category → which catalog families belong in its picker. `flooring` None = any.
# Extending a category's catalog reach = add a rule here, nothing else.
_CATALOG_RULES = [
    {"category": "finish", "flooring": {"lvt"}, "vendor": "msi", "families": ["LVT"]},
    {"category": "finish", "flooring": {"ceramic", "porcelain", "stone"}, "vendor": "msi", "families": ["Tile"]},
    {"category": "finish", "flooring": {"hardwood"}, "vendor": "msi", "families": ["Engineered Hardwood"]},
    {"category": "mortar", "flooring": None, "vendor": "schluter", "families": ["SET"]},
    {"category": "primer", "flooring": None, "vendor": "schluter", "families": ["PRIMER"]},
    {"category": "membrane_uncoupling", "flooring": None, "vendor": "schluter", "families": ["DITRA"]},
    {"category": "membrane_waterproofing", "flooring": None, "vendor": "schluter", "families": ["KERDI"]},
    {"category": "base", "flooring": None, "vendor": "schluter", "families": ["DESIGNBASE"]},
    {"category": "transition", "flooring": None, "vendor": "schluter", "families": _SCHLUTER_PROFILES},
    {"category": "trim", "flooring": None, "vendor": "schluter", "families": _SCHLUTER_PROFILES},
]


def _slug(s: str) -> str:
    """ascii-folded, lowercased, alnum-preserving slug ("Schlüter-Systems" →
    "schluter-systems", "E135/RAK50AG" → "e135-rak50ag")."""
    folded = unicodedata.normalize("NFKD", s or "").encode("ascii", "ignore").decode()
    out = "".join(c if c.isalnum() else "-" for c in folded.lower())
    while "--" in out:
        out = out.replace("--", "-")
    return out.strip("-")


def _vendor_slug(vendor: str) -> str:
    s = _slug(vendor)
    return _VENDOR_SLUGS.get(s, s)


def _iter_sb_products():
    """(vendor_name, product) across the whole Sourcebook, file order preserved."""
    for v in sourcebook.load_sourcebook()["vendors"]:
        for p in v["products"]:
            yield v["vendor"], p


def _sb_entry(vendor: str, p: dict) -> dict:
    """A Sourcebook product as a picker entry — allowlisted fields only (dollar-free
    at the source, but never spread a raw dict into a response)."""
    e = {
        "product_key": p.get("key", ""),
        "name": p.get("name", ""),
        "manufacturer": vendor,
        "kind": p.get("kind", ""),
        "unit": p.get("unit", ""),
        "package": p.get("package", ""),
        # True only with TDS-verified rate data — the auto-quantity gate. Mirrors
        # tests/test_ladders.py, which guarantees it for every spread-rate rung.
        # grout_defaults / sealant_defaults are coverage data in COMPUTED form — the rate is
        # derived from geometry (tile+joint, or the bead) instead of read off a table, which is
        # more exact than a tabulated row, not less. Verified means "we can compute it from
        # published inputs", never "someone typed a number".
        "coverage_verified": bool(p.get("trowels") or p.get("coverage")
                                  or p.get("grout_defaults") or p.get("sealant_defaults")),
        # Sourcebook products carry no size/color/finish variants — the estimator
        # sets those on the row's spec-detail field. Catalog entries DO autofill.
        "spec_attrs": {},
        "datasheet_url": p.get("datasheet_url", ""),
        "source": "sourcebook",
    }
    # The rate data travels WITH the entry — `coverage_verified: True` beside no inputs
    # would be an unauditable claim, and the picker/agent has to be able to show its work.
    for k in ("tier", "trowels", "coverage", "grout_defaults", "sealant_defaults", "note"):
        if p.get(k):
            e[k] = p[k]
    return e


def _cat_entry(vendor: str, vslug: str, family: str, item: dict, category: str) -> dict:
    """A catalog item as a picker entry. ALLOWLIST ONLY — the catalog feed carries
    prices/price tiers and they must never reach this response."""
    name = (item.get("description") or item.get("name") or "").strip()
    code = (item.get("code") or "").strip()
    key = f"cat:{vslug}/{_slug(code)}" if code else f"cat:{vslug}/{_slug(family)}/{_slug(name)}"
    attrs = {k.strip().lower().replace(" ", "_"): v.strip()
             for k, v in (item.get("facets") or {}).items()
             if isinstance(v, str) and v.strip()}
    e = {
        "product_key": key,
        "name": name,
        "manufacturer": vendor,
        "family": family,
        "kind": category,
        "unit": item.get("unit", ""),
        # False unless the catalog item itself carries a verified rate — no
        # category defaults, ever (a guessed spread rate under-orders invisibly).
        "coverage_verified": bool(item.get("trowels") or item.get("coverage")),
        "spec_attrs": attrs,          # size/color/finish/… → spec-detail autofill
        "source": "catalog",
    }
    if code:
        e["code"] = code
    for k in ("trowels", "coverage"):
        if item.get(k):
            e[k] = item[k]
    return e


def _ladder_category_names() -> set[str]:
    return {c["category"] for block in sourcebook.load_ladders()["ladders"]
            for c in block.get("categories", [])}


def _ladder_keys(category: str, flooring: str) -> list[str]:
    """The rung keys for (flooring, category), ladder order verbatim.

    A block listing the flooring type `any` matches every finish. It is last in the
    file, and a block that lacks the asked-for category falls through to the next
    one, so a type with its own rung still wins — the wildcard only fills a category
    nothing above answered. Waterproofing is why it exists: a membrane is substrate
    work, not a tile product."""
    for block in sourcebook.load_ladders()["ladders"]:
        fts = block.get("flooring_types", [])
        if flooring not in fts and "any" not in fts:
            continue
        for c in block.get("categories", []):
            if c["category"] == category:
                return list(c.get("keys", []))
    return []


def _recommended(category: str, flooring: str) -> list[dict]:
    if category in _ladder_category_names():
        # Laddered category: the ladder IS the list, verbatim. Ladders are
        # per-flooring, so no flooring → no ladder (the picker always knows its
        # condition's flooring type).
        if not flooring:
            return []
        by_key = {p["key"]: (v, p) for v, p in _iter_sb_products() if p.get("key")}
        out = []
        for key in _ladder_keys(category, flooring):
            hit = by_key.get(key)
            if hit:
                out.append(_sb_entry(hit[0], hit[1]))
        return out
    # No ladder anywhere for this category (transition, trim, prep, …): fall back
    # to the Sourcebook products of that kind — the curated alternates the
    # dropdowns show today — filtered by flooring when both sides declare it.
    out = []
    for vendor, p in _iter_sb_products():
        if p.get("kind") != category:
            continue
        fts = p.get("flooring_types") or []
        if flooring and fts and flooring not in fts:
            continue
        out.append(_sb_entry(vendor, p))
    return out


def _catalog_section(category: str, flooring: str) -> list[dict]:
    rules = [r for r in _CATALOG_RULES
             if r["category"] == category
             and (r["flooring"] is None or (flooring and flooring in r["flooring"]))]
    if not rules:
        return []
    out = []
    for fam in catalog.list_families():
        vslug = _vendor_slug(fam["vendor"])
        if not any(r["vendor"] == vslug and fam["name"] in r["families"] for r in rules):
            continue
        full = catalog.get_family(fam["vendor"], fam["name"]) or {}
        for item in full.get("items", []):
            if item.get("discontinued"):
                continue
            out.append(_cat_entry(fam["vendor"], vslug, fam["name"], item, category))
    return out


def _q_match(q: str, e: dict) -> bool:
    return any(q in (e.get(f) or "").lower() for f in ("name", "manufacturer", "code"))


# Synonyms → the ladder file's real categories (#89/#90). The resolver's public
# vocabulary IS ladders.yaml's; these translate the common estimating terms
# callers reach for. setting_material is flooring-aware — the setting bed under
# tile is mortar, under resilient/wood it's adhesive; with no flooring context
# both are searched. "membrane" fans out to both membrane_* categories (which
# is also what puts DITRA/KERDI in the catalog section for it).
_TILE_FLOORING = {"ceramic", "porcelain", "stone", "tile"}
_ALIASES: dict[str, tuple[str, ...]] = {
    "membrane": ("membrane_uncoupling", "membrane_waterproofing"),
    "waterproofing": ("membrane_waterproofing",),
    "uncoupling": ("membrane_uncoupling",),
    "thinset": ("mortar",),
    "setting_bed": ("mortar",),
}


def _expand_category(cat: str, fl: str) -> list[str]:
    if cat == "setting_material":
        if fl in _TILE_FLOORING:
            return ["mortar"]
        return ["adhesive"] if fl else ["mortar", "adhesive"]
    return list(_ALIASES.get(cat, (cat,)))


def known_categories() -> list[str]:
    """Every category the resolver can answer for: ladder categories, catalog
    rules, Sourcebook kinds, and the alias vocabulary. Returned on empty
    resolutions so a caller (human picker or agent) self-corrects instead of
    concluding 'no requirement'."""
    kinds = {p.get("kind") for _, p in _iter_sb_products() if p.get("kind")}
    rules = {r["category"] for r in _CATALOG_RULES}
    aliases = set(_ALIASES) | {"setting_material"}
    return sorted(_ladder_category_names() | kinds | rules | aliases)


def resolve(category: str = "", flooring: str = "", q: str = "") -> dict:
    """{"recommended": […], "catalog": […]} for a build-up row's category. Unknown
    category/flooring → empty sections plus known_categories (feature absent,
    not broken — and the caller learns the vocabulary instead of guessing).
    `q` = case-insensitive substring over name/manufacturer/code, both sections."""
    cat = (category or "").strip().lower().replace(" ", "_")
    fl = (flooring or "").strip().lower()
    needle = (q or "").strip().lower()
    if not cat:
        return {"recommended": [], "catalog": []}
    cats = _expand_category(cat, fl)
    recommended, cat_entries, seen_r, seen_c = [], [], set(), set()
    for c in cats:   # alias fan-out: merge in alias order, dedupe by product_key
        for e in _recommended(c, fl):
            if e["product_key"] not in seen_r:
                seen_r.add(e["product_key"])
                recommended.append(e)
        for e in _catalog_section(c, fl):
            if e["product_key"] not in seen_c:
                seen_c.add(e["product_key"])
                cat_entries.append(e)
    if needle:
        recommended = [e for e in recommended if _q_match(needle, e)]
        cat_entries = [e for e in cat_entries if _q_match(needle, e)]
    out = {"recommended": recommended, "catalog": cat_entries}
    if cats != [cat]:
        out["resolved_category"] = cats
    if not recommended and not cat_entries:
        out["known_categories"] = known_categories()
    return out
