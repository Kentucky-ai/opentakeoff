"""Shared product/SKU identity — ONE source of truth for how a specified finish
reads on the bid sheet, the Vendor RFQ, and the PO. Keeping this in one place is
the whole point: the same finish must read identically everywhere so there's no
confusion on what's what when it goes to a rep or a supplier."""
from __future__ import annotations


def ntag(t: str) -> str:
    """Normalize a schedule tag for matching — drop spaces/parens/case so a scope's
    'SP-B-2 (Opt 1)' lines up with the finish schedule's 'SP-B-2(OPT1)'."""
    return "".join(c for c in (t or "").upper() if c.isalnum() or c == "-")


def index_by_tag(finish_schedule, products) -> tuple[dict, dict]:
    """(fs_by_tag, prod_by_tag), both keyed by normalized tag."""
    fs_by_tag = {ntag(r.tag): r for r in (finish_schedule or []) if getattr(r, "tag", "")}
    prod_by_tag = {ntag(p.finish_tag): p for p in (products or []) if getattr(p, "finish_tag", "")}
    return fs_by_tag, prod_by_tag


def finish_identity(finish_tag: str, product, fs_by_tag: dict, prod_by_tag: dict) -> str:
    """The specified product/SKU for a finish, as a display string. Prefers the
    verbatim finish schedule (mfr · product/model · color · size) matched by
    normalized tag; falls back to the parsed product (mfr · name) by the passed
    product_ref then by tag. Empty when nothing is specified."""
    key = ntag(finish_tag)
    fs = fs_by_tag.get(key)
    if fs:
        label = " · ".join(s.strip() for s in (fs.manufacturer, fs.product, fs.color, fs.size) if s and s.strip())
        if label:
            return label
    p = product or prod_by_tag.get(key)
    if p:
        # The extraction usually leads the product NAME with the manufacturer already
        # ("TEC", "TEC 3-in-1 …") — prefixing it again reads as "TEC TEC 3-in-1 …" on
        # every surface that shows this string (RFQ, PO, bid sheet).
        mfr, name = (getattr(p, "manufacturer", "") or "").strip(), (getattr(p, "name", "") or "").strip()
        prefix = "" if (mfr and name.lower().startswith(mfr.lower())) else mfr
        label = " ".join(s for s in (prefix, name) if s).strip()
        if label:
            return label
    return ""
