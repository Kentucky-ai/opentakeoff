"""Why an estimate line carries the item and the price it does — in words, and when the documents disagree.

Audit #32 (2026-10-30): RF-1, whose own A631 legend entry reads "TARKETT · LVT iD LATITUDE", was priced with
"Rubber Tile Labor" because its flooring type had been read as rubber from the code; RB-1 rubber base took
"Vinyl Base Labor" because the base recipe names vinyl for every base. Nothing on the line said where the labor
item came from. This module is the one place that:

  * names the material family a label or product text describes (``kind_of``),
  * decides whether a labor item contradicts the condition's own product (``labor_conflict``),
  * says, per line, which item was matched and why (``match_reason``).

Pure: no I/O, no pricing. pricing.price_model and the documents build-up (doc_conditions_api) call it.
"""
from __future__ import annotations

import re

# The labor row a condition carries when nothing it was built from says which install labor it takes: the type
# was never set, or the type and the condition's own product disagree. It prices nothing until the estimator
# chooses (a production rate or a typed rate) — never a guess.
CHOOSE_LABOR = "Choose labor item"

# Material families, most specific first. A label matches the first family whose pattern it contains.
_KINDS = (
    ("terrazzo", r"TERRAZZO"),
    ("LVT", r"\bLVT\b|\bLVP\b|LUXURY VINYL|\bLVF\b"),
    ("VCT", r"\bVCT\b|COMPOSITION TILE|EXCELON|\bSDT\b|STATIC[- ]DISSIPATIVE|STATIC CONTROL"),
    ("sheet vinyl", r"SHEET VINYL|HETEROGENEOUS|HOMOGENEOUS"),
    ("rubber", r"RUBBER"),
    ("vinyl", r"VINYL"),
    ("carpet", r"CARPET|BROADLOOM"),
    ("tile", r"PORCELAIN|CERAMIC|QUARRY|MOSAIC|\bTILE LABOR\b"),
    ("wood", r"HARDWOOD|WOOD FLOOR|ENGINEERED WOOD"),
    ("epoxy", r"EPOXY|RESINOUS"),
)
# A generic "vinyl" label is compatible with the specific vinyl families; everything else must agree exactly.
_COMPATIBLE = {frozenset(("vinyl", "LVT")), frozenset(("vinyl", "VCT")), frozenset(("vinyl", "sheet vinyl"))}


def kind_of(text: str) -> str:
    """The material family a label or product description names, or "" when it names none."""
    t = f" {str(text or '').upper()} "
    for name, pattern in _KINDS:
        if re.search(pattern, t):
            return name
    return ""


def labor_conflict(labor_item: str, product_texts) -> str:
    """A sentence when the labor item's family contradicts the condition's own product, else ""."""
    labor = kind_of(labor_item)
    if not labor:
        return ""
    for text in product_texts:
        product = kind_of(text)
        if not product:
            continue
        if product == labor or frozenset((product, labor)) in _COMPATIBLE:
            return ""
        return (f"The product is {product} (“{_short(text)}”), but “{labor_item}” is {labor} labor. "
                "Choose the labor item for this product.")
    return ""


def _short(text: str, n: int = 60) -> str:
    s = " ".join(str(text or "").split())
    return s if len(s) <= n else s[: n - 1] + "…"


_TYPE_WORDS = {"carpet_tile": "carpet tile", "lvt": "LVT", "vct": "VCT", "sheet_vinyl": "sheet vinyl", "base": "base",
               "rubber": "rubber", "carpet": "broadloom carpet", "ceramic": "ceramic tile", "porcelain": "porcelain tile",
               "stone": "stone tile", "hardwood": "wood", "transition": "transition", "stairs": "stairs"}


def type_words(flooring_type: str) -> str:
    return _TYPE_WORDS.get(str(flooring_type or ""), str(flooring_type or "").replace("_", " "))


def match_reason(line: dict, *, cost_item_name: str = "", flooring_type: str = "") -> str:
    """Which item priced this line and why, in the estimator's words (never a field name)."""
    how = str(line.get("matched_by") or "")
    label = line.get("item") or ""
    if how == "override":
        return f"Your price for “{label}”" + (f" on {line['finish_tag']}" if line.get("price_scope") == "finish" else "")
    if how == "productivity":
        rate = line.get("units_per_hour")
        unit = line.get("production_unit") or line.get("unit") or ""
        return f"Production rate {rate:g} {unit}/crew-hour × crew cost" if isinstance(rate, (int, float)) else "Company production rate"
    if how == "costbook_ref":
        return f"Company cost item “{cost_item_name or label}”, chosen on the build-up"
    if how == "costbook":
        return f"Company cost item “{cost_item_name or label}”, matched by name"
    if how == "item":
        return f"Price list row “{label}”, matched by name"
    if how.startswith("product:"):
        return "Price list row for the specified product"
    if how == "project_material":
        return f"Project material price for “{label}”"
    if how == "stub":
        return "Placeholder $1.00 a unit: no price source has this item"
    if how in ("unmatched", "feed_unit_mismatch"):
        return f"No price source has “{label}”: type a price"
    if how == "tbd":
        return "Product not selected yet: price it once the selection is made"
    if how == "scope_unresolved":
        return "Who supplies this is not set"
    if how == "by_owner":
        return "Owner supplies this material"
    if how == "by_others":
        return "Supplied by others"
    if how == "installed":
        return "Installed price per unit (material and labor)"
    if how == "installed_included":
        return "Included in the installed price"
    if how.startswith("equipment"):
        return "Company equipment rate"
    if how == "choose_item":
        return ("No labor item chosen: the condition's material type is not set" if flooring_type in ("", "unknown")
                else "No labor item chosen: the condition's type and its product disagree")
    if how in ("costbook_ref_missing", "costbook_ref_unpriced", "costbook_unit_mismatch", "binding_missing",
               "productivity_unit_mismatch"):
        return "The chosen company cost needs attention"
    if how == "addon":
        return "Your allowance"
    return ""


def labor_item_reason(item: str, flooring_type: str, product_texts) -> str:
    """Where a labor line's item came from: the condition's type, checked against its product."""
    if item == CHOOSE_LABOR:
        return ""
    words = type_words(flooring_type)
    product = next((kind_of(t) for t in product_texts if kind_of(t)), "")
    if flooring_type in ("", "unknown"):
        return f"“{item}” is the company's general install labor; the condition's material type is not set"
    if product:
        return f"Labor for {words} (the condition's type); the product reads {product}"
    return f"Labor for {words} (the condition's type); no schedule or legend names the product"
