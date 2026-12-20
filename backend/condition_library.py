"""My conditions — the company's reusable condition templates, for every trade.

An estimator sets a condition up once (its tag, trade, what it measures, its look, its height or depth, and what it
is priced with) and every later project adds it in one click. Entries come from three places:

* a condition a person creates or prices on a job (``remember_from_save``, called by the canvas annotations save):
  it is saved here automatically, deduplicated by trade + tag, and updated when its look, inputs or pricing change
  on a job. A condition marked ``library_opt_out`` on the job is never saved, and opting out removes the entry that
  condition itself created;
* a price-list import (``suggest_from_items`` / ``from_items``): one condition per material item (and per labor-only
  item), measure kind from the unit, priced from that item and its labor twin — the same rule as the canvas's
  lib/assemblies.js ``listAssembly`` (waste as a FRACTION);
* the company's assemblies (``from_assemblies``).

Storage is ``WORKSPACE/library/conditions.json`` beside the rest of the company library: the workspace is one per
tenant, so nothing here is shared between companies. Entries hold references (cost item ids, an assembly id) and
quantity rules, never a price: the estimate prices from the cost library when the condition is used.
"""
from __future__ import annotations

import math
import re
from typing import Any

import company_library as lib
from collab.workspace import Lock
from modules.estimator_guide.extract_merge import norm_tag

_LOCK = Lock("condition_library")

MEASURE_KINDS = ("area", "linear", "count", "volume")
# The unit an item is priced in → what a condition measures to buy it. lib/assemblies.js UNIT_FAMILY, plus a lump sum
# and a pair/set, which are counted.
UNIT_MEASURE = {"sf": "area", "sy": "area", "sq": "area", "m2": "area", "msf": "area", "lf": "linear", "m": "linear",
                "ea": "count", "each": "count", "ls": "count", "pr": "count", "set": "count",
                "cy": "volume", "cf": "volume", "m3": "volume"}
WRITER_ROLES = ("precon_manager", "estimator", "lead")
SOURCES = ("project", "import", "assembly", "manual", "schedule")
PRICING_KINDS = ("none", "list", "assembly", "buildup")
MAX_ENTRIES = 3000
MAX_ROWS = 60
MAX_TAG = 60
MAX_NAME = 120

# A condition made from a list gets a look of its own, so it reads the same on every job: the canvas's high-contrast
# defaults (frontend lib/conditionDefaults.js HIGH_CONTRAST / AREA_HATCHES); lines and counts carry no hatch.
PALETTE = ("#2563eb", "#059669", "#d97706", "#9333ea", "#0891b2", "#ea580c", "#4f46e5", "#0d9488",
           "#65a30d", "#86198f", "#0284c7", "#b8860b", "#2f7d54", "#c96442")
AREA_HATCHES = ("diag", "grid", "diag2", "cross", "horiz", "vert", "lvp", "tile24")


def default_look(index: int, measure_kind: str) -> dict:
    color = PALETTE[index % len(PALETTE)]
    hatch = "solid" if measure_kind in ("linear", "count") else AREA_HATCHES[index % len(AREA_HATCHES)]
    return {"color": color, "fill": color, "hatch": hatch}


_HEX = re.compile(r"#[0-9a-fA-F]{6}")
_HATCH = re.compile(r"[a-z0-9_]{1,24}")
_PARAM = re.compile(r"[A-Za-z][A-Za-z0-9_]{0,31}")
_REF = re.compile(r"[A-Za-z0-9_:\-]{1,80}")


def _path():
    return lib.root() / "conditions.json"


VERSION = 2
LEGS = ("rise_ft", "drop_ft")   # a linear condition's vertical legs (frontend lib/shapeMetrics.js linearVerticalFt)


def package_trade(trade) -> str:
    """The trade a condition is filed under: a project's work-package trade. The company's saved trade names (the trade
    catalog ids, settings.trades_in_scope) are the same words for every trade but one: "doors and windows" is the
    package trade "doors_windows". Conditions made in company setup were filed under the catalog id, so a project's Add
    condition (which lists the "doors_windows" entries) said none were saved."""
    import trade_catalog
    text = str(trade or "").strip().lower()
    known = trade_catalog.find(text)
    if known is not None and (text == known.id or text == known.label.lower()) and text != known.trade:
        return known.trade   # the catalog id, or its label as the Make conditions dialog takes it typed ("Doors & windows")
    return text


def migrate(data) -> tuple[list[dict], bool]:
    """The stored entries at the current VERSION, and whether anything changed.

    v1 -> v2 (2026-11-20): rise_ft / drop_ft became first-class fields beside pitch_rise. Before, saving a job's condition
    dropped them (template_from_condition never read them) and an .otprofile import kept them inside params, where adding
    the condition to a job never turned them back into legs. A v1 entry's params.rise_ft / drop_ft move up; nothing else
    changes."""
    rows = data.get("conditions") if isinstance(data, dict) else None
    rows = [r for r in rows if isinstance(r, dict) and r.get("id")] if isinstance(rows, list) else []
    version = data.get("version") if isinstance(data, dict) else None
    changed = False
    if not isinstance(version, int) or version < 2:
        for r in rows:
            params = r.get("params") if isinstance(r.get("params"), dict) else {}
            for leg in LEGS:
                if leg in params:
                    value = _number(params.pop(leg), 0, 500)
                    if value and leg not in r:
                        r[leg] = value
                    changed = True
            if "params" in r and not params:
                r.pop("params")
        changed = changed or bool(rows) and version != VERSION
    for r in rows:   # an entry filed under a catalog id ("doors and windows") moves to its package trade
        if isinstance(r.get("trade"), str) and package_trade(r["trade"]) != r["trade"]:
            r["trade"] = package_trade(r["trade"])
            changed = True
    return rows, changed


def _load() -> list[dict]:
    rows, changed = migrate(lib._read_json(_path(), {}))
    if changed:
        with _LOCK:
            _save(rows)
    return rows


def _save(rows: list[dict]) -> None:
    lib._write_json(_path(), {"version": VERSION, "conditions": rows})


def _text(value, limit: int) -> str:
    return re.sub(r"\s+", " ", re.sub(r"[\x00-\x1f\x7f]", "", str(value or ""))).strip()[:limit]


def _number(value, lo=0.0, hi=1e6):
    if value in (None, "") or isinstance(value, bool):
        return None
    try:
        number = float(value)
    except (TypeError, ValueError):
        return None
    return number if math.isfinite(number) and lo <= number <= hi else None


def measure_for_unit(unit: str) -> str | None:
    """The measure kind an item's unit takes off: SF/SY/SQ → area, LF → linear, EA → count, CY → volume.
    None for a unit that names a package (gal, roll, box): the estimator picks what is measured."""
    return UNIT_MEASURE.get(str(unit or "").strip().lower().rstrip("."))


# a pail or bag of something (joint compound 4.5 GAL, thinset 50 LB): sold each, but what it covers is never counted off a plan
_BULK_PACK = re.compile(r"\b\d+(?:\.\d+)?\s*(?:gal|gallons?|lbs?|#|oz)\b|\b(?:pails?|buckets?|bags?)\b", re.I)


def purchase_cover(item: dict) -> tuple[str, float] | None:
    """(measure kind, SF one purchase unit covers) for an item sold in a unit the plan is not measured in but converts to
    exactly: a sheet whose size its name states ("5/8 TYPE X GWB 4x12" by the SHT: 48 SF) and a thousand SF (MSF). The
    condition measures SF and orders whole sheets. Nothing is guessed: a sheet with no size stated is not converted."""
    import library_units as U
    unit, _ = U.read_unit(item.get("unit") or "", supplier=False)
    if unit == "sheet":
        sf = U.sheet_sf(f"{item.get('name') or ''} {item.get('description') or ''}")
        return ("area", sf) if sf else None
    if unit == "msf":
        return ("area", 1000.0)
    return None


def bulk_pack(item: dict) -> bool:
    """An item priced each that is a pail, bag or bucket of material: what is measured for it is the estimator's call, never
    a count (a drywall list's "JOINT COMPOUND AP 4.5 GAL", EA, made a Count condition — TTV walk 2026-12-10)."""
    return measure_for_unit(item.get("unit")) == "count" and bool(_BULK_PACK.search(str(item.get("name") or "")))


def _covered_rows(item: dict, labor: dict | None, cover: float, waste: float) -> list[dict]:
    """The build-up rows of a condition priced from a sheet or MSF item: each measured SF orders 1/cover of a unit, rounded up."""
    def row(x, role, w):
        return {"item": x.get("name") or "", "role": role, "unit": x.get("unit") or "ea", "basis": "area_sf", "cost_item_ref": x["id"],
                "cost_category": x.get("category") or ("labor" if role == "labor" else "material"), "waste_pct": w, "coverage": cover}
    out = [row(item, "finish", waste)]
    if labor:
        out.append(row(labor, "labor", 0))
    return out


def entry_key(trade: str, tag: str) -> tuple[str, str]:
    """Dedupe identity: the trade and the tag's identity key (RF-1 == rf 1), as the canvas compares tags."""
    return (str(trade or "").strip().lower(), norm_tag(tag))


# ── normalizing one entry ──────────────────────────────────────────────────────

def _rows(rows) -> list[dict]:
    """Build-up rows as a reusable recipe: the quantity rule and its cost references, no row identity, no quantities
    measured on a job, no document citations. Rows that point at nothing in the company library (a document
    placeholder, a typed row) are a project's own and are not kept."""
    from modules.estimator_guide.model import BuildupComponent
    out = []
    for row in rows if isinstance(rows, list) else []:
        if not isinstance(row, dict) or not (row.get("cost_item_ref") or row.get("productivity_ref")):
            continue
        clean = {k: v for k, v in row.items() if k not in ("key", "origin", "inherited", "origin_key", "basis_qty",
                                                           "basis_from", "formula_inputs", "source", "source_refs",
                                                           "citations", "doc_ref", "pencil", "unit_cost")}
        try:
            component = BuildupComponent.model_validate(clean)
        except ValueError:
            continue
        if not math.isfinite(component.waste_pct) or not 0 <= component.waste_pct <= 1:
            continue
        component.basis_qty = None
        dumped = component.model_dump(mode="json", exclude_none=True)
        for name in ("key", "formula_inputs", "basis_from"):   # each use mints its own row identities
            dumped.pop(name, None)
        out.append(dumped)
        if len(out) >= MAX_ROWS:
            break
    return out


def _pricing(raw) -> dict:
    raw = raw if isinstance(raw, dict) else {}
    kind = str(raw.get("kind") or "none")
    if kind not in PRICING_KINDS:
        raise lib.LibraryError(422, "unknown pricing kind")
    out: dict[str, Any] = {"kind": kind}
    for field in ("item_id", "labor_item_id", "assembly_id"):
        value = str(raw.get(field) or "").strip()
        if value:
            if not _REF.fullmatch(value):
                raise lib.LibraryError(422, f"{field} is not a valid reference")
            out[field] = value
    if raw.get("assembly_name"):
        out["assembly_name"] = _text(raw["assembly_name"], MAX_NAME)
    if raw.get("waste_pct") not in (None, ""):
        waste = _number(raw.get("waste_pct"), 0, 1)
        if waste is None:
            raise lib.LibraryError(422, "waste is a fraction between 0 and 1 (0.10 = 10 %)")
        out["waste_pct"] = round(waste, 6)
    rows = _rows(raw.get("rows"))
    if rows:
        out["rows"] = rows
    if kind == "list" and "item_id" not in out:
        raise lib.LibraryError(422, "a price-list condition names its cost item")
    if kind == "assembly" and "assembly_id" not in out:
        raise lib.LibraryError(422, "an assembly condition names its assembly")
    if kind == "buildup" and not rows:
        out = {"kind": "none"}
    return out


def check_typed_numbers(raw) -> None:
    """What a person typed in the Library (pitch, rise / drop legs, height / depth inputs), refused when it is out of range.
    `normalize` drops a bad number so a job's own condition can always save; a typed edit must say so instead, or the
    estimator sees "saved" and the pitch silently reads as flat. Raises LibraryError(422)."""
    if not isinstance(raw, dict):
        return
    for field, label, hi in (("pitch_rise", "pitch (inches of rise per 12)", 48), ("rise_ft", "rise (ft)", 500), ("drop_ft", "drop (ft)", 500)):
        if raw.get(field) not in (None, "") and _number(raw[field], 0, hi) is None:
            raise lib.LibraryError(422, f"{label} is a number from 0 to {hi:g}")
    for name, value in (raw.get("params") or {}).items() if isinstance(raw.get("params"), dict) else ():
        if value not in (None, "") and _number(value) is None:
            raise lib.LibraryError(422, f"{str(name).replace('_', ' ')} must be a number, zero or more")


def normalize(raw: dict) -> dict:
    """The stored fields of one entry from a request or a project condition. Raises LibraryError(422)."""
    if not isinstance(raw, dict):
        raise lib.LibraryError(422, "a condition must be an object")
    tag = _text(raw.get("tag"), MAX_TAG)
    if not tag:
        raise lib.LibraryError(422, "name the condition (its tag, e.g. RF-1)")
    trade = package_trade(_text(raw.get("trade"), 80))
    if not trade:
        raise lib.LibraryError(422, "choose the condition's trade")
    kind = "count" if raw.get("measure_kind") == "each" else str(raw.get("measure_kind") or "area")
    if kind not in MEASURE_KINDS:
        raise lib.LibraryError(422, "measure kind is area, linear, count or volume")
    out: dict[str, Any] = {"tag": tag, "name": _text(raw.get("name"), MAX_NAME) or tag, "trade": trade, "measure_kind": kind}
    look = raw.get("look") if isinstance(raw.get("look"), dict) else {}
    clean_look = {}
    if _HEX.fullmatch(str(look.get("color") or "")):
        clean_look["color"] = look["color"].lower()
    if look.get("fill") == "none" or _HEX.fullmatch(str(look.get("fill") or "")):
        clean_look["fill"] = str(look["fill"]).lower()
    if _HATCH.fullmatch(str(look.get("hatch") or "")):
        clean_look["hatch"] = look["hatch"]
    if clean_look:
        out["look"] = clean_look
    params = {}
    for name, value in (raw.get("params") or {}).items() if isinstance(raw.get("params"), dict) else ():
        number = _number(value)
        if str(name) in LEGS:      # legs are their own fields (v2); one sent inside params is lifted below
            continue
        if _PARAM.fullmatch(str(name)) and number is not None and len(params) < 32:
            params[str(name)] = number
    if params:
        out["params"] = params
    pitch = _number(raw.get("pitch_rise"), 0, 48)
    if pitch:
        out["pitch_rise"] = pitch
    raw_params = raw.get("params") if isinstance(raw.get("params"), dict) else {}
    for leg in LEGS:
        value = _number(raw.get(leg) if raw.get(leg) not in (None, "") else raw_params.get(leg), 0, 500)
        if value:
            out[leg] = value
    if trade == "flooring" and raw.get("flooring_type") and raw.get("flooring_type") != "unknown":
        out["flooring_type"] = _text(raw["flooring_type"], 40)
    out["pricing"] = _pricing(raw.get("pricing"))
    source = str(raw.get("source") or "manual")
    out["source"] = source if source in SOURCES else "manual"
    if raw.get("source_ref"):
        out["source_ref"] = _text(raw["source_ref"], 120)
    if raw.get("notes"):
        out["notes"] = _text(raw["notes"], 300)
    return out


_CONTENT = ("tag", "name", "trade", "measure_kind", "look", "params", "pitch_rise", "rise_ft", "drop_ft", "flooring_type", "pricing", "notes")


def _content(entry: dict) -> dict:
    return {k: entry[k] for k in _CONTENT if k in entry}


# ── reads ────────────────────────────────────────────────────────────────────

def list_entries(trade: str | None = None) -> list[dict]:
    rows = _load()
    if trade:
        want = package_trade(trade)
        rows = [r for r in rows if r.get("trade") == want]
    return sorted(rows, key=lambda r: (r.get("trade", ""), norm_tag(r.get("tag")), r.get("tag", "")))


PRICE_STATUSES = ("priced", "needs", "sample", "missing", "none")


def price_status(entry: dict, items: dict, assemblies: dict | None = None) -> str:
    """What a condition prices with RIGHT NOW, from the cost items it references (never from the stored pricing kind
    alone): "none" (no pricing), "missing" (an item it names is gone), "needs" (an item has no price — a placeholder
    imported as needs price), "sample" (a labeled sample price is still in use) or "priced". A condition made from a
    needs-price item must never read "priced" (e2e P0-6)."""
    pricing = entry.get("pricing") or {}
    kind = pricing.get("kind") or "none"
    if kind == "none":
        return "none"
    refs = [pricing.get("item_id"), pricing.get("labor_item_id"), *(r.get("cost_item_ref") for r in pricing.get("rows") or [])]
    if kind == "assembly" and not pricing.get("rows"):
        template = (assemblies or {}).get(pricing.get("assembly_id"))
        if template is None:
            return "missing"
        refs += [c.get("cost_item_ref") for c in template.get("components") or []]
    refs = [r for r in dict.fromkeys(refs) if r]
    if not refs:
        return "none" if kind != "assembly" else "priced"
    rows = [items.get(r) for r in refs]
    if any(r is None for r in rows):
        return "missing"
    if any(r.get("unit_cost") in (None, "") for r in rows):
        return "needs"
    if any(r.get("sample") for r in rows):
        return "sample"
    return "priced"


def with_price_status(rows: list[dict]) -> list[dict]:
    """The entries with their live ``price_status`` (a read-time field, never stored)."""
    try:
        import costbook
        items = costbook.load().get("items") or {}
    except Exception:  # noqa: BLE001 - an unreadable cost library: nothing reads as priced
        items = {}
    try:
        assemblies = {t["id"]: t for t in lib.list_templates("assembly")}
    except Exception:  # noqa: BLE001
        assemblies = {}
    return [{**r, "price_status": price_status(r, items, assemblies)} for r in rows]


def get(entry_id: str) -> dict:
    entry_id = lib.check_id(entry_id, allow_builtin=False)
    found = next((r for r in _load() if r["id"] == entry_id), None)
    if found is None:
        raise lib.LibraryError(404, "condition not found")
    return found


# ── writes ───────────────────────────────────────────────────────────────────

def _upsert_into(rows: list[dict], clean: dict, by: str, *, origin: dict | None = None) -> tuple[dict, str]:
    """Add `clean` to `rows`, or update the entry with the same trade + tag. Returns (entry, action) where action
    is "created", "updated" or "unchanged"."""
    key = entry_key(clean["trade"], clean["tag"])
    found = next((r for r in rows if entry_key(r.get("trade"), r.get("tag")) == key), None)
    now = lib._now()
    implied = bool(clean.pop("measure_implied", False))
    if found is None:
        if len(rows) >= MAX_ENTRIES:
            raise lib.LibraryError(422, f"your conditions are limited to {MAX_ENTRIES}; delete some first")
        entry = {"id": lib._new_id(), **clean, "created_by": by, "created_at": now, "updated_by": by, "updated_at": now,
                 **({"origin": origin} if origin else {})}
        rows.append(entry)
        return entry, "created"
    if clean.get("source") == "project":
        # The job's condition is what the estimator uses now: its look and inputs replace the saved ones (a height
        # cleared on the job clears here). The library's own name and notes stay.
        merged = _content(clean)
        merged.update({k: found[k] for k in ("name", "notes") if k in found})
        if implied and found.get("measure_kind"):
            merged["measure_kind"] = found["measure_kind"]   # the job's condition did not say: the saved measure stands
    else:
        merged = {**_content(found), **_content(clean)}
    # A save that names no pricing never wipes the pricing a condition already carries.
    if clean.get("pricing", {}).get("kind") == "none" and found.get("pricing", {}).get("kind") not in (None, "none"):
        merged["pricing"] = found["pricing"]
    if merged == _content(found):
        return found, "unchanged"
    for k in _CONTENT:
        found.pop(k, None)
    found.update(merged, updated_by=by, updated_at=now)
    return found, "updated"


def save(raw: dict, *, by: str = "") -> tuple[dict, str]:
    clean = normalize(raw)
    with _LOCK:
        rows = _load()
        entry, action = _upsert_into(rows, clean, by)
        if action != "unchanged":
            _save(rows)
    return entry, action


def update(entry_id: str, raw: dict, *, by: str = "") -> dict:
    """Edit one entry from the Library (rename, retrade, relook, reprice). A new trade + tag that another entry
    already has is refused rather than merged silently."""
    entry_id = lib.check_id(entry_id, allow_builtin=False)
    with _LOCK:
        rows = _load()
        found = next((r for r in rows if r["id"] == entry_id), None)
        if found is None:
            raise lib.LibraryError(404, "condition not found")
        clean = normalize({**_content(found), "source": found.get("source"), **(raw or {})})
        key = entry_key(clean["trade"], clean["tag"])
        if any(r is not found and entry_key(r.get("trade"), r.get("tag")) == key for r in rows):
            raise lib.LibraryError(409, f"you already have a {clean['trade']} condition tagged {clean['tag']}")
        # a waste typed here is the estimator's own: a later change of the company default leaves it alone
        if (clean.get("pricing") or {}).get("waste_pct") != (found.get("pricing") or {}).get("waste_pct"):
            found["waste_by_hand"] = True
        for k in _CONTENT:
            found.pop(k, None)
        found.update({k: clean[k] for k in _CONTENT if k in clean}, updated_by=by, updated_at=lib._now())
        _save(rows)
    return found


def delete(entry_id: str) -> None:
    entry_id = lib.check_id(entry_id, allow_builtin=False)
    with _LOCK:
        rows = _load()
        kept = [r for r in rows if r["id"] != entry_id]
        if len(kept) == len(rows):
            raise lib.LibraryError(404, "condition not found")
        _save(kept)


# ── from a project condition (auto-save) ──────────────────────────────────────

LINEAR_FLOORING = ("base", "transition")      # flooring types measured in LF (frontend lib/measurePolicy.js LINEAR_ONLY)


def template_from_condition(condition: dict) -> dict | None:
    """The library entry a canvas condition makes, or None when it cannot be one (no tag, a pending AI draft, a
    floor-level twin of another condition)."""
    if not isinstance(condition, dict):
        return None
    tag = _text(condition.get("finish_tag"), MAX_TAG)
    if not tag or condition.get("variant_of") or (condition.get("origin") or {}).get("reviewed") is False:
        return None
    trade = _text(condition.get("trade"), 80).lower() or "flooring"
    params = dict(condition.get("params") or {}) if isinstance(condition.get("params"), dict) else {}
    if condition.get("height_ft") not in (None, "", 0) and "height_ft" not in params:
        params["height_ft"] = condition.get("height_ft")
    rows = _rows(condition.get("buildup"))
    assembly_id = str(condition.get("assembly_id") or "")
    if assembly_id.startswith("list:"):
        finish = next((r for r in rows if r.get("role") != "labor"), None)
        labor = next((r for r in rows if r.get("role") == "labor" or r.get("cost_category") == "labor"), None)
        pricing = {"kind": "list", "item_id": assembly_id[5:], **({"labor_item_id": labor["cost_item_ref"]} if labor and labor.get("cost_item_ref") else {}),
                   **({"waste_pct": finish.get("waste_pct", 0)} if finish else {}), "rows": rows}
    elif assembly_id and _REF.fullmatch(assembly_id):
        pricing = {"kind": "assembly", "assembly_id": assembly_id, "assembly_name": condition.get("assembly_name") or "", "rows": rows}
    elif rows:
        pricing = {"kind": "buildup", "rows": rows}
    else:
        pricing = {"kind": "none"}
    # A flooring condition on a job carries its measure in its flooring type, not measure_kind: base and transitions
    # are linear, the rest default to area. That default is only implied, so it never overwrites the measure of the
    # library entry the condition came from (a linear rubber base added to a job read back as "area": _upsert_into).
    measure = condition.get("measure_kind") or ("linear" if condition.get("flooring_type") in LINEAR_FLOORING else "")
    try:
        out = normalize({"tag": tag, "name": tag, "trade": trade, "measure_kind": measure or "area",
                          "look": {k: condition.get(k) for k in ("color", "fill", "hatch")}, "params": params,
                          "pitch_rise": condition.get("pitch_rise"), "rise_ft": condition.get("rise_ft"), "drop_ft": condition.get("drop_ft"),
                          "flooring_type": condition.get("flooring_type"),
                          "pricing": pricing, "source": "project"})
    except lib.LibraryError:
        return None
    if not measure:
        out["measure_implied"] = True
    return out


def _eligible(condition: dict, template: dict) -> bool:
    """Saved when the person set it up themselves (typed it, or added it from these conditions) or priced it with
    the company's own costs. A finish adopted from this job's plans and never priced stays the job's own: its tag
    names a product on this job's schedule, not a company standard."""
    return condition.get("created_via") in ("typed", "library") or template["pricing"]["kind"] != "none"


def remember_from_save(project_id: str, prior_doc: dict, body: dict, user: dict) -> list[dict]:
    """Called after a person's canvas save. Saves each condition this save created or changed (look, inputs,
    pricing) into the company's conditions. Returns [{condition_id, id, action}]. Never raises for one bad
    condition; an agent, service or read-only caller saves nothing."""
    if (user or {}).get("role") not in WRITER_ROLES:
        return []
    prior = {c.get("id"): c for c in (prior_doc or {}).get("conditions") or [] if isinstance(c, dict)}
    work = []
    for condition in (body or {}).get("conditions") or []:
        if not isinstance(condition, dict):
            continue
        before = prior.get(condition.get("id"))
        if condition.get("library_opt_out"):
            if before is not None and not before.get("library_opt_out"):
                work.append(("forget", condition, None))
            continue
        template = template_from_condition(condition)
        if template is None or not _eligible(condition, template):
            continue
        if before is not None and not before.get("library_opt_out"):
            old = template_from_condition(before)
            if old is not None and _content(old) == _content(template) and old.get("measure_implied") == template.get("measure_implied"):
                continue
        work.append(("save", condition, template, before))
    if not work:
        return []
    by = user.get("name", "")
    results = []
    with _LOCK:
        rows = _load()
        changed = False
        for action, condition, template, *was in work:
            if action == "save" and was and was[0] is not None:
                rows, moved = _follow_rename(rows, project_id, was[0], template)
                changed = changed or moved
            if action == "forget":
                mine = [r for r in rows if (r.get("origin") or {}).get("project_id") == project_id
                        and (r.get("origin") or {}).get("condition_id") == condition.get("id")]
                if mine:
                    rows = [r for r in rows if r not in mine]
                    changed = True
                    results.append({"condition_id": condition.get("id"), "id": mine[0]["id"], "action": "removed"})
                continue
            try:
                entry, done = _upsert_into(rows, template, by, origin={"project_id": project_id, "condition_id": condition.get("id")})
            except lib.LibraryError:
                continue
            if done != "unchanged":
                changed = True
            results.append({"condition_id": condition.get("id"), "id": entry["id"], "action": done})
        if changed:
            _save(rows)
    return results


# ── from a price list ─────────────────────────────────────────────────────────

def _follow_rename(rows: list[dict], project_id: str, before: dict, template: dict) -> tuple[list[dict], bool]:
    """A condition renamed on its job: the company condition it made takes the new name (tester W14: "Your
    conditions" kept every former name, RF-7, RF-7A, RF-7B, after two renames on one job). Only the entry this very
    condition made is renamed (its origin); when the new name is another entry's already, that entry is the one the
    save updates and the former name goes. Returns (rows, changed)."""
    old = template_from_condition(before)
    old_tag = old["tag"] if old else _text(before.get("finish_tag"), MAX_TAG)
    old_trade = old["trade"] if old else (_text(before.get("trade"), 80).lower() or "flooring")
    new_key = entry_key(template["trade"], template["tag"])
    if not old_tag or entry_key(old_trade, old_tag) == new_key:
        return rows, False
    origin = {"project_id": project_id, "condition_id": before.get("id")}
    mine = next((r for r in rows if r.get("origin") == origin and entry_key(r.get("trade"), r.get("tag")) == entry_key(old_trade, old_tag)), None)
    if mine is None:
        return rows, False
    if any(r is not mine and entry_key(r.get("trade"), r.get("tag")) == new_key for r in rows):
        return [r for r in rows if r is not mine], True
    if str(mine.get("name") or "").strip() in ("", old_tag):
        mine["name"] = template["tag"]
    mine.update(tag=template["tag"], trade=template["trade"])
    return rows, True


def _same(a, b) -> bool:
    return str(a or "").strip().lower() == str(b or "").strip().lower() and bool(str(a or "").strip())


def _exact_labor_twin(item: dict, items: list[dict]) -> dict | None:
    if not item or item.get("category") == "labor":
        return None
    labor = [x for x in items if x.get("category") == "labor" and x.get("id") != item.get("id")]
    return (next((x for x in labor if item.get("code") and _same(x.get("code"), item.get("code"))), None)
            or next((x for x in labor if _same(x.get("name"), item.get("name")) or _same(x.get("name"), f"{item.get('name')} labor")), None)
            or next((x for x in labor if item.get("code") and _same(x.get("code"), f"{item.get('code')}-L")), None))


def _words(text) -> set[str]:
    return set(re.findall(r"[a-z]{3,}", str(text or "").lower()))


def labor_choices(item: dict, items: list[dict]) -> list[dict]:
    """The labor items that could go with a material: its exact twin alone, else the labor items sold in its unit, those
    sharing words with it first. A labor $/unit sheet names tasks ("Paint walls 2 coats"), not products, so nothing
    matched and every condition priced material only (trade check 2026-11-21). The twin of lib/assemblies.js."""
    if not item or item.get("category") == "labor":
        return []
    exact = _exact_labor_twin(item, items)
    if exact:
        return [exact]
    unit = str(item.get("unit") or "").strip().lower()
    if not unit:
        return []
    mine = _words(f"{item.get('name')} {item.get('code') or ''} {item.get('description') or ''}")
    found = [(i, x) for i, x in enumerate(items) if x.get("category") == "labor" and x.get("id") != item.get("id")
             and str(x.get("unit") or "").strip().lower() == unit]
    found.sort(key=lambda p: (-len(_words(p[1].get("name")) & mine), p[0]))
    return [x for _, x in found]


def labor_twin(item: dict, items: list[dict]) -> dict | None:
    """The labor item that goes with a material item without asking: its own twin, linked explicitly (same code, else
    same name, "<name> labor" or "<code>-L", as library_drop.with_labor_twins pairs them). The only labor item in its
    unit is a choice (labor_choices), never attached by itself (founder rule: labor is offered; QA 2026-12-15 CPT-1 took
    LVT-1's install labor). The Python twin of lib/assemblies.js laborTwin (they must agree)."""
    return _exact_labor_twin(item, items)


def _item_trade(item: dict, book: dict) -> str:
    """The item's own trade (set by the Library drop), else the trade its cost code names (Library → Cost codes), else ''."""
    if item.get("trade"):
        return _text(item["trade"], 80).lower()
    code = str(item.get("cost_code") or "")
    if not code:
        return ""
    row = book.get("cost_codes", {}).get(code) or next((c for c in book.get("cost_codes", {}).values() if _same(c.get("code"), code)), None)
    return _text((row or {}).get("trade"), 80).lower()


def suggest_from_items(book: dict, item_ids: list[str] | None = None, trade: str = "") -> list[dict]:
    """One proposed condition per material item (and per labor item no material carries) — what "Make conditions
    from these items" shows before anything is saved. Labor twins ride with their material and are not offered on
    their own. Each suggestion: {item_id, tag, name, trade, measure_kind, needs_trade, needs_measure, unit, waste_pct,
    labor_item_id, labor_name, existing_id, pricing}."""
    items = list(book.get("items", {}).values())
    carried = {t["id"] for t in (_exact_labor_twin(x, items) for x in items) if t}
    wanted = set(item_ids) if item_ids is not None else None
    existing = {entry_key(r.get("trade"), r.get("tag")): r["id"] for r in _load()}
    default_trade = package_trade(_text(trade, 80))
    out = []
    for item in sorted(items, key=lambda x: (str(x.get("code") or ""), str(x.get("name") or ""))):
        if wanted is not None and item.get("id") not in wanted:
            continue
        if item.get("category") == "labor" and item.get("id") in carried:
            continue
        packed = bulk_pack(item)
        cover = purchase_cover(item)
        # a pail of compound takes no labor by its unit ("each"): the stud labor offered with it confused a drywall estimator
        labor = _exact_labor_twin(item, items) if packed else labor_twin(item, items)
        measure = None if packed else (cover[0] if cover else measure_for_unit(item.get("unit")))
        item_trade = package_trade(_item_trade(item, book)) or default_trade
        tag = _text(item.get("code"), MAX_TAG) or _text(item.get("name"), MAX_TAG)
        name = _text(f"{item.get('code')} {item.get('name')}" if item.get("code") else item.get("name"), MAX_NAME)
        waste = 0 if item.get("category") == "labor" else round((_number(item.get("suggested_waste"), 0, 100) or 0) / 100, 6)
        pricing = {"kind": "list", "item_id": item["id"], **({"labor_item_id": labor["id"]} if labor else {}), "waste_pct": waste}
        out.append({"item_id": item["id"], "tag": tag, "name": name, "trade": item_trade, "measure_kind": measure or "count",
                    "cost_code": _text(item.get("cost_code"), 40),
                    "price_status": price_status({"pricing": pricing}, book.get("items", {})),
                    "needs_trade": not item_trade, "needs_measure": measure is None, "unit": item.get("unit") or "ea",
                    "category": item.get("category") or "material", "waste_pct": waste,
                    "labor_item_id": labor["id"] if labor else "", "labor_name": labor.get("name", "") if labor else "",
                    "coverage": cover[1] if cover else None,
                    "labor_choices": [] if labor or packed else [{"id": x["id"], "name": x.get("name", ""), "unit_cost": x.get("unit_cost")}
                                                       for x in labor_choices(item, items)[:6]],
                    "existing_id": existing.get(entry_key(item_trade, tag), "") if item_trade else "", "pricing": pricing})
    return out


def from_items(book: dict, picks: list[dict], *, trade: str = "", by: str = "", source_ref: str = "") -> dict:
    """Save conditions made from price-list items into the company's conditions (never into a project).
    `picks` = [{item_id, trade?, measure_kind?, tag?, name?}] — the dialog's choices; anything not stated comes from
    the item (suggest_from_items). Returns {created, updated, unchanged, conditions, errors}."""
    if not isinstance(picks, list) or not picks:
        raise lib.LibraryError(422, "choose at least one item")
    if len(picks) > 2000:
        raise lib.LibraryError(422, "make at most 2000 conditions at once")
    ids = [str((p or {}).get("item_id") or "") for p in picks if isinstance(p, dict)]
    suggestions = {s["item_id"]: s for s in suggest_from_items(book, ids, trade)}
    labor_ids = {x["id"] for x in book.get("items", {}).values() if x.get("category") == "labor"}
    counts = {"created": 0, "updated": 0, "unchanged": 0}
    saved, errors = [], []
    with _LOCK:
        rows = _load()
        for pick in picks:
            item_id = str((pick or {}).get("item_id") or "")
            suggestion = suggestions.get(item_id)
            if suggestion is None:
                why = "is a labor twin; it prices with its material item" if item_id in labor_ids else "is not in the cost library"
                errors.append({"item_id": item_id, "message": f"item {why}"})
                continue
            raw = {**suggestion, "source": "import", **({"source_ref": source_ref} if source_ref else {}),
                   **{k: pick[k] for k in ("trade", "measure_kind", "tag", "name") if pick.get(k)}}
            if not raw.get("trade"):
                errors.append({"item_id": item_id, "message": f"choose a trade for {suggestion['name']}"})
                continue
            # the labor the estimator picked when several could go with the item (one click in the dialog)
            picked = str((pick or {}).get("labor_item_id") or "")
            if picked and picked in labor_ids and suggestion.get("category") != "labor":
                raw["pricing"] = {**suggestion["pricing"], "labor_item_id": picked}
            # sold by the sheet (or MSF) and measured as an area: the rows order whole sheets of what was measured
            cover = suggestion.get("coverage")
            if cover and raw.get("measure_kind") == "area" and suggestion.get("category") != "labor":
                lid = raw["pricing"].get("labor_item_id")
                item = book.get("items", {}).get(item_id)
                labor = book.get("items", {}).get(lid) if lid else None
                if item:
                    raw["pricing"] = {**raw["pricing"], "rows": _covered_rows(item, labor, cover, suggestion.get("waste_pct") or 0)}
            try:
                clean = normalize(raw)
                key = entry_key(clean["trade"], clean["tag"])
                if not any(entry_key(r.get("trade"), r.get("tag")) == key for r in rows):   # a new one: its own look
                    clean["look"] = default_look(sum(r.get("trade") == clean["trade"] for r in rows), clean["measure_kind"])
                entry, action = _upsert_into(rows, clean, by, origin={"item_id": item_id})
            except lib.LibraryError as exc:
                errors.append({"item_id": item_id, "message": exc.message})
                continue
            counts[action] += 1
            saved.append(entry)
        if counts["created"] or counts["updated"]:
            _save(rows)
    return {**counts, "conditions": saved, "errors": errors}


# ── from the company's assemblies ─────────────────────────────────────────────

def from_assemblies(assembly_ids: list[str] | None = None, *, by: str = "") -> dict:
    """One condition per company assembly that has build-up rows, priced with that assembly."""
    import suites
    wanted = set(assembly_ids) if assembly_ids else None
    templates = [t for t in lib.list_templates("assembly") if not t.get("builtin") and t.get("components")
                 and (wanted is None or t["id"] in wanted)]
    if not templates:
        raise lib.LibraryError(422, "no assemblies with build-up rows to make conditions from")
    counts = {"created": 0, "updated": 0, "unchanged": 0}
    saved, errors = [], []
    with _LOCK:
        rows = _load()
        for template in templates:
            trade = (template.get("trade") or "").strip().lower() or ("flooring" if suites.is_on("flooring") else "general")
            try:
                clean = normalize({"tag": template["name"], "name": template["name"], "trade": trade,
                                   "measure_kind": template.get("measure_kind") or "area", "params": template.get("params") or {},
                                   "pricing": {"kind": "assembly", "assembly_id": template["id"], "assembly_name": template["name"]},
                                   "source": "assembly", "source_ref": template["id"]})
                key = entry_key(clean["trade"], clean["tag"])
                if not any(entry_key(r.get("trade"), r.get("tag")) == key for r in rows):
                    clean["look"] = default_look(sum(r.get("trade") == clean["trade"] for r in rows), clean["measure_kind"])
                entry, action = _upsert_into(rows, clean, by, origin={"assembly_id": template["id"]})
            except lib.LibraryError as exc:
                errors.append({"assembly_id": template["id"], "message": exc.message})
                continue
            counts[action] += 1
            saved.append(entry)
        if counts["created"] or counts["updated"]:
            _save(rows)
    return {**counts, "conditions": saved, "errors": errors}



# ── the company default waste moved: offer it to the conditions still at the old one ──────────────────────────────────
def _at_old_default(row: dict, old: float) -> bool:
    """Made from a price list (so its waste was inherited, never typed), never edited by hand, not a count, and still
    at the previous company default."""
    pr = row.get("pricing") or {}
    return (row.get("source") == "import" and not row.get("waste_by_hand") and row.get("measure_kind") != "count"
            and pr.get("kind") in ("list", "buildup", "assembly") and abs(float(pr.get("waste_pct") or 0) - old) < 1e-9)


def waste_default_candidates(old_pct: float) -> list[str]:
    old = round(float(old_pct) / 100, 6)
    return [r["id"] for r in _load() if _at_old_default(r, old)]


def apply_waste_default(old_pct: float, new_pct: float, *, by: str = "") -> list[str]:
    """Move every candidate from the old default to the new one; returns the ids changed (the undo's list)."""
    old, new = round(float(old_pct) / 100, 6), round(float(new_pct) / 100, 6)
    if not 0 <= new <= 1:
        raise lib.LibraryError(422, "waste is between 0 and 100 %")
    with _LOCK:
        rows = _load()
        hit = [r for r in rows if _at_old_default(r, old)]
        for r in hit:
            r["pricing"] = {**r["pricing"], "waste_pct": new}
            r["updated_by"], r["updated_at"] = by, lib._now()
        if hit:
            _save(rows)
    return [r["id"] for r in hit]


def restore_waste_default(ids: list[str], old_pct: float, new_pct: float) -> int:
    """Undo of apply_waste_default: only entries still at the new default go back (a waste typed since is left)."""
    old, new = round(float(old_pct) / 100, 6), round(float(new_pct) / 100, 6)
    want = set(ids or [])
    with _LOCK:
        rows = _load()
        n = 0
        for r in rows:
            pr = r.get("pricing") or {}
            if r["id"] in want and not r.get("waste_by_hand") and abs(float(pr.get("waste_pct") or 0) - new) < 1e-9:
                r["pricing"] = {**pr, "waste_pct": old}
                n += 1
        if n:
            _save(rows)
    return n


def library_pricing_for(tag: str, product: str = "", trade: str = "") -> dict | None:
    """The company library's price-list pricing for a condition an agent adds (test 2026-11-21: the person's own agent
    added FLR-1 and got the recipe's unpriced "Carpet Tile Labor" while the library's FLR-1 condition carried a priced
    carpet item and a priced labor line). The library condition with this tag first (its item and labor item),
    else a cost item whose name, alias or code is the product the agent named, with its exact labor twin.
    {item, labor, waste_frac} or None. Never raises."""
    try:
        import costbook
        items = list((costbook.load().get("items") or {}).values())
        by_id = {i.get("id"): i for i in items}
        ntag = _norm_key(tag)
        for entry in list_entries():
            if _norm_key(entry.get("tag")) != ntag or (trade and package_trade(entry.get("trade")) not in (package_trade(trade), "")):
                continue
            p = entry.get("pricing") or {}
            item = by_id.get(p.get("item_id")) if p.get("kind") == "list" else None
            if item:
                labor = by_id.get(p.get("labor_item_id")) or _exact_labor_twin(item, items)
                w = p.get("waste_pct")
                return {"item": item, "labor": labor, "waste_frac": float(w) if w is not None else (float(item.get("suggested_waste") or 0) / 100)}
        want = _norm_key(product)
        if want:
            for item in items:
                if item.get("category") == "labor":
                    continue
                names = [item.get("name"), item.get("code"), *(item.get("aliases") or [])]
                if any(_norm_key(n) == want for n in names if n):
                    return {"item": item, "labor": _exact_labor_twin(item, items), "waste_frac": float(item.get("suggested_waste") or 0) / 100}
    except Exception:  # noqa: BLE001 - linking to the library is a convenience; the document build-up stands without it
        return None
    return None


def _norm_key(text) -> str:
    return " ".join(str(text or "").lower().replace("-", " ").split())
