"""Materials catalog — read-only vendor price books.

Each vendor is one gitignored JSON under backend/data/{vendor}_catalog.json,
produced by scripts/import_*.py. All share the generic facet-driven shape:

    {vendor, currency, source, families:[
        {name, count, facets:[<ordered keys>],
         facet_values:{<key>:[values]}, items:[{..., facets:{<key>:<value>}}]}]}

The picker is generic: pick a family, render one dropdown per `facets` entry from
`facet_values`, filter `items`. Adding a vendor = drop in an importer; no code here
or in the UI changes. Files are small + change rarely, so we cache by mtime.
"""
from __future__ import annotations

import json
from pathlib import Path
from typing import Any, Optional

from config import BACKEND_DIR

DATA_DIR = BACKEND_DIR / "data"

_cache: dict[Path, tuple[float, dict]] = {}


def _load_file(f: Path) -> Optional[dict]:
    try:
        mtime = f.stat().st_mtime
    except OSError:
        return None
    hit = _cache.get(f)
    if hit and hit[0] == mtime:
        return hit[1]
    try:
        data = json.loads(f.read_text())
    except (ValueError, OSError):
        return None
    _cache[f] = (mtime, data)
    return data


def _catalogs() -> list[dict]:
    if not DATA_DIR.exists():
        return []
    out = []
    for f in sorted(DATA_DIR.glob("*_catalog.json")):
        data = _load_file(f)
        if data:
            out.append(data)
    return out


def list_families() -> list[dict[str, Any]]:
    """Every family across every vendor, as lightweight summaries for the picker."""
    out = []
    for cat in _catalogs():
        vendor = cat.get("vendor", "")
        for fam in cat.get("families", []):
            out.append({
                "vendor": vendor,
                "name": fam.get("name", ""),
                "count": fam.get("count", len(fam.get("items", []))),
                "facets": fam.get("facets", []),
            })
    return out


def get_family(vendor: str, name: str) -> Optional[dict[str, Any]]:
    """A full family (facets + facet_values + items) for one vendor, by name."""
    for cat in _catalogs():
        if cat.get("vendor", "").lower() != vendor.lower():
            continue
        for fam in cat.get("families", []):
            if fam.get("name", "").lower() == name.lower():
                return {"vendor": cat.get("vendor", ""),
                        "currency": cat.get("currency", "USD"), **fam}
    return None
