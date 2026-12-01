# SPDX-License-Identifier: AGPL-3.0-only
# Copyright 2026 Kentucky AI and the OpenTakeoff contributors. Ported from Kentucky-ai/opentakeoff (7e3986b);
# see THIRD-PARTY-NOTICES.md.
"""Estimator profile (.otprofile) import and export, mapped onto Premium's company library (2026-11-20).

The open-source app keeps an estimator's working environment in ONE portable file (web/src/lib/profile.js, schema
``opentakeoff.profile.v1``): condition templates, a material library, saved assemblies, report and company settings.
Premium keeps the same things as company records, so a profile maps onto them:

    condition_templates  -> "My conditions" (condition_library.py): tag, trade, measure, look, height / thickness /
                            rise / drop, pitch. Upserted by trade + tag, like every save there.
    assembly_library     -> assembly templates (company_library kind "assembly"): each item a component whose quantity
                            is its basis / per (or basis x per for an "each" item), its waste a fraction.
    material_library, stamp_library, report_*, company_profiles, estimating_defaults
                         -> not mapped, and the preview says so: Premium prices from the company cost library (which a
                            profile carries no prices for), and company identity and proposal terms live in Settings.

Importing MERGES; it never replaces or deletes anything already in the library (the open-source apply replaces a
browser's own environment; here the records are the company's). Export writes the same v1 schema from the company library.

Material rows (a template's materials and the material library) are MATCHED to company cost items, never guessed
(plan decision 2026-11-20): a row matches when exactly one cost item has its code, or its name (or an alias) and its unit.
Anything else needs the person: pick an existing item, create one (a company admin), or skip. The plan lists each row
with its candidates; the import refuses (409) while a row needing a choice has none. A matched or picked row becomes a
build-up row on its condition referencing the cost item (coverage from the profile's per / basis), never a price.
"""
from __future__ import annotations

import math
from datetime import datetime, timezone

import re

import company_library as lib
import condition_library as conditions

PROFILE_SCHEMA = "opentakeoff.profile.v1"
NOT_MAPPED = {
    "stamp_library": "stamps are not part of Premium's company library",
    "report_templates": "report layouts live in the estimate and proposal templates",
    "report_theme": "report layouts live in the estimate and proposal templates",
    "company_profiles": "company identity is set in Settings",
    "estimating_defaults": "markups and proposal terms are set in Settings and the estimate template",
}
# open-source tag prefixes (web/src/lib/tradeSuites.ts) -> Premium catalog trades, for a template that names no trade
PREFIX_TRADES = (("RF-", "roofing"), ("SD-", "siding"), ("SF-", "siding"), ("GL-", "glazing"), ("ACT-", "acoustical ceiling"),
                 ("P-", "plumbing"), ("E-", "electrical"), ("FA-", "fire alarm"), ("LV-", "low voltage"))
BASIS_IN = {"area": "area_sf", "linear": "perimeter_lf", "count": "count", "seam_lf": "seam_lf"}
BASIS_OUT = {v: k for k, v in BASIS_IN.items()}
MAX_ITEMS = 500


def is_profile_file(name: str) -> bool:
    return str(name or "").lower().endswith(".otprofile")


def parse_profile(raw) -> dict:
    """A parsed v1 profile (from text or an already-parsed object). Raises ValueError with the open-source wording."""
    import json
    p = raw
    if isinstance(raw, (str, bytes)):
        try:
            p = json.loads(raw)
        except ValueError:
            raise ValueError("Couldn't apply profile: the file isn't valid JSON.") from None
    if not isinstance(p, dict):
        raise ValueError("Couldn't apply profile: not a profile file.")
    if p.get("schema") != PROFILE_SCHEMA:
        raise ValueError(f"Couldn't apply profile: version \"{p.get('schema') or 'unknown'}\" — this build reads "
                         f"{PROFILE_SCHEMA}. Update OpenTakeoff and try again.")
    return p


def _section(profile: dict, name: str) -> list:
    """A profile section as a bounded list: a section that is not a list (a hand-edited file) reads as empty."""
    value = profile.get(name)
    return value[:MAX_ITEMS] if isinstance(value, list) else []


def _tag_of(template: dict) -> str:
    """A template's finish tag: a string (or a number a spreadsheet wrote), never a list or an object."""
    tag = template.get("finish_tag")
    return str(tag).strip() if isinstance(tag, (str, int, float)) and not isinstance(tag, bool) else ""


def _num(v):
    try:
        n = float(v)
    except (TypeError, ValueError):
        return None
    return n if math.isfinite(n) and n >= 0 else None


def _trade_for(template: dict, default: str) -> str:
    if str(template.get("trade") or "").strip():
        return str(template["trade"]).strip().lower()
    tag = _tag_of(template).upper()
    return next((t for p, t in PREFIX_TRADES if tag.startswith(p)), default)


def _condition_entry(t: dict, default_trade: str) -> dict:
    params = {k: v for k in ("height_ft", "thickness_in", "depth_ft") if (v := _num(t.get(k))) is not None and v > 0}
    legs = {k: v for k in ("rise_ft", "drop_ft") if (v := _num(t.get(k))) is not None and v > 0}
    kind = t.get("measure_kind") if t.get("measure_kind") in conditions.MEASURE_KINDS else "area"
    # the template's waste (a percent in the profile, a fraction in the library): the export writes it, so the import
    # reads it back — a round trip through a profile keeps a condition's waste
    waste = _num(t.get("waste_pct"))
    pricing = {"kind": "none", **({"waste_pct": min(1.0, waste / 100)} if waste else {})}
    return {"tag": _tag_of(t), "name": str(t.get("name") or _tag_of(t) or "").strip(),
            "trade": _trade_for(t, default_trade), "measure_kind": kind,
            "look": {k: t[k] for k in ("color", "fill", "hatch") if isinstance(t.get(k), str)},
            "params": params, **legs, "pitch_rise": _num(t.get("pitch_rise")), "pricing": pricing,
            "source": "import", "source_ref": "otprofile"}


def _assembly_body(a: dict, default_trade: str) -> tuple[dict, list[str]]:
    comps, dropped = [], []
    for it in a.get("items") or []:
        if not isinstance(it, dict) or not str(it.get("name") or "").strip():
            continue
        per = _num(it.get("per"))
        basis = BASIS_IN.get(it.get("basis") or "area")
        if not per or basis is None:
            dropped.append(f"{it.get('name')}: no quantity rule (per = {it.get('per')!r})")
            continue
        each = it.get("rule") == "each"            # `per` units per 1 basis unit; otherwise 1 unit per `per` basis units
        waste = _num(it.get("waste_pct"))
        comps.append({"item": str(it["name"])[:160], "role": "material", "unit": str(it.get("unit") or "ea")[:24] or "ea",
                      "basis": basis, "coverage": (1 / per) if each else per,
                      **({"waste_pct": min(1.0, waste / 100)} if waste else {}),
                      **({"spec": str(it["note"])[:300]} if it.get("note") else {}), "cost_category": "material"})
    return {"name": str(a.get("name") or "").strip()[:120], "trade": default_trade, "measure_kind": "area", "params": {},
            "components": comps, "description": "Imported from an .otprofile."[:200]}, dropped


_UNITS = {"sf": "sf", "sqft": "sf", "ft2": "sf", "sy": "sy", "sqyd": "sy", "yd2": "sy", "lf": "lf", "ft": "lf", "lnft": "lf",
          "ea": "ea", "each": "ea", "pc": "ea", "pcs": "ea", "gal": "gal", "gallon": "gal", "box": "box", "ctn": "box",
          "carton": "box", "roll": "roll", "rl": "roll", "bag": "bag", "sq": "sq", "square": "sq", "tube": "tube"}


def _norm_name(text) -> str:
    return " ".join(re.findall(r"[a-z0-9]+", str(text or "").lower()))


def _norm_unit(unit) -> str:
    u = re.sub(r"[^a-z0-9]", "", str(unit or "").lower())
    return _UNITS.get(u, u)


def _candidates(row: dict, book: dict) -> tuple[str | None, list[dict]]:
    """(the one confident match or None, up to five candidates best first), from the cost import's own row mapper
    (costbook.match_candidates, the Library import review's item_match), so a material row of a profile and a row of a
    price list are matched to the company's cost items alike: same cost type (material), a compatible unit, then the
    alias, the code or most of the name. Confident: exactly one item with the row's code, else exactly one whose name or
    alias is the row's (an alias is the person's earlier "Use this item" answer). Never a fuzzy pick."""
    import costbook
    raw = {"name": row.get("name") or "", "code": row.get("code") or "", "unit": row.get("unit") or ""}
    found = costbook.match_candidates(book, raw, "material", limit=5)
    name = _norm_name(row.get("name"))
    by_code = [c for c in found if c["why"] == "code"]
    exact = [c for c in found if c["why"] == "alias" or (name and _norm_name(c["name"]) == name)]
    confident = (by_code[0]["id"] if len(by_code) == 1 else
                 exact[0]["id"] if len(exact) == 1 and not by_code else None)
    return confident, [{"item_id": c["id"], "name": c["name"] or "", "unit": c["unit"] or "", "code": c["code"] or "",
                        "why": c["why"], "score": c["score"]} for c in found]


def _material_rows(profile: dict) -> list[dict]:
    """Every material row of the profile with a stable key: t<template>m<row> for a template's, lib<n> for the library."""
    out = []
    for ti, t in enumerate(_section(profile, "condition_templates")):
        if not isinstance(t, dict):
            continue
        for mi, m in enumerate(t.get("materials") or []):
            if isinstance(m, dict) and str(m.get("name") or "").strip():
                out.append({"key": f"t{ti}m{mi}", "template": _tag_of(t), **_row_fields(m)})
    for li, m in enumerate(_section(profile, "material_library")):
        if isinstance(m, dict) and str(m.get("name") or "").strip():
            out.append({"key": f"lib{li}", "template": "", **_row_fields(m)})
    return out


def _row_fields(m: dict) -> dict:
    return {"name": str(m["name"]).strip()[:160], "unit": str(m.get("unit") or "")[:24], "code": str(m.get("code") or m.get("sku") or "")[:60],
            "per": _num(m.get("per")), "basis": m.get("basis") if m.get("basis") in BASIS_IN else "area",
            "rule": m.get("rule"), "waste_pct": _num(m.get("waste_pct")), "price": _num(m.get("price"))}


def _buildup_row(m: dict, item_id: str) -> dict | None:
    """A matched template material as a library build-up row (the profile's quantity rule, the cost item's price)."""
    if not m.get("per"):
        return None
    each = m.get("rule") == "each"
    return {"item": m["name"], "role": "material", "unit": m["unit"] or "ea", "basis": BASIS_IN[m["basis"]],
            "coverage": (1 / m["per"]) if each else m["per"], "cost_item_ref": item_id, "cost_category": "material",
            **({"waste_pct": min(1.0, m["waste_pct"] / 100)} if m.get("waste_pct") else {})}


def plan_import(profile: dict, default_trade: str = "flooring") -> dict:
    """What an import would do, validated, without writing anything."""
    default_trade = str(default_trade or "flooring").strip().lower()
    have_conditions = {conditions.entry_key(r.get("trade"), r.get("tag")) for r in conditions.list_entries()}
    have_assemblies = {str(t.get("name") or "").strip().lower() for t in lib.list_templates("assembly") if not t.get("builtin")}
    out = {"name": profile.get("name") or "", "conditions": [], "assemblies": [], "skipped": [],
           "not_mapped": [{"section": k, "why": why} for k, why in NOT_MAPPED.items()
                          if profile.get(k) not in (None, [], {}, "")]}
    import costbook
    book = costbook.load()
    out["materials"] = []
    in_file: dict = {}
    asm_in_file: dict = {}
    for m in _material_rows(profile):
        confident, candidates = _candidates(m, book)
        out["materials"].append({**m, "status": "matched" if confident else "needs_choice", "item_id": confident,
                                 "candidates": candidates})
    for t in _section(profile, "condition_templates"):
        if not isinstance(t, dict) or not _tag_of(t):
            out["skipped"].append({"section": "condition_templates", "why": "a template with no finish tag"})
            continue
        entry = _condition_entry(t, default_trade)
        try:
            clean = conditions.normalize(entry)
        except lib.LibraryError as exc:
            out["skipped"].append({"section": "condition_templates", "tag": entry["tag"], "why": exc.message})
            continue
        key = conditions.entry_key(clean["trade"], clean["tag"])
        if key in in_file:     # the same trade + tag twice in one file: the first stands, the repeat is named, not silently merged
            out["skipped"].append({"section": "condition_templates", "tag": entry["tag"],
                                   "why": f"the same {clean['trade']} tag as {in_file[key]} earlier in this file"})
            continue
        in_file[key] = clean["tag"]
        action = "update" if key in have_conditions else "create"
        out["conditions"].append({"entry": clean, "action": action,
                                  "materials": [m["key"] for m in out["materials"] if m["template"] == clean["tag"]]})
    for a in _section(profile, "assembly_library"):
        if not isinstance(a, dict):
            continue
        body, dropped = _assembly_body(a, default_trade)
        if not body["name"] or not body["components"]:
            out["skipped"].append({"section": "assembly_library", "name": body["name"], "why": "no named item with a quantity rule"})
            continue
        try:
            lib._normalize_template("assembly", body)
        except lib.LibraryError as exc:
            out["skipped"].append({"section": "assembly_library", "name": body["name"], "why": exc.message})
            continue
        if body["name"].lower() in asm_in_file:
            out["skipped"].append({"section": "assembly_library", "name": body["name"],
                                   "why": f"the same name as {asm_in_file[body['name'].lower()]} earlier in this file"})
            continue
        asm_in_file[body["name"].lower()] = body["name"]
        action = "exists" if body["name"].lower() in have_assemblies else "create"
        out["assemblies"].append({"body": body, "action": action, "items_dropped": dropped})
    return out


def resolve_materials(plan: dict, decisions: dict | None, *, can_create: bool) -> dict:
    """Each material row's outcome: {key: {"item_id"} | {"create": {...}} | {"skip": True}}. A confident match stands
    unless the person chose otherwise; a row needing a choice must have one. Raises LibraryError before anything is
    written: 409 naming the rows still to decide, 403 for a create without the cost-library right, 422 for a bad pick."""
    import costbook
    items = costbook.load().get("items") or {}
    decisions = decisions if isinstance(decisions, dict) else {}
    out, missing = {}, []
    for m in plan.get("materials") or []:
        d = decisions.get(m["key"])
        if not isinstance(d, dict):
            if m["status"] == "matched":
                out[m["key"]] = {"item_id": m["item_id"]}
            else:
                missing.append(m["key"])
            continue
        if d.get("skip") is True:
            out[m["key"]] = {"skip": True}
        elif d.get("item_id"):
            if str(d["item_id"]) not in items:
                raise lib.LibraryError(422, f"{m['key']}: no cost item {d['item_id']!r}")
            out[m["key"]] = {"item_id": str(d["item_id"])}
        elif isinstance(d.get("create"), dict):
            if not can_create:
                raise lib.LibraryError(403, "only a company admin can add items to the cost library")
            out[m["key"]] = {"create": {"name": str(d["create"].get("name") or m["name"])[:160],
                                        "unit": str(d["create"].get("unit") or m["unit"] or "ea")[:24],
                                        **({"code": str(d["create"]["code"])[:60]} if d["create"].get("code") or m.get("code") else {}),
                                        **({"unit_cost": d["create"]["unit_cost"]} if _num(d["create"].get("unit_cost")) is not None else {})}}
            if "code" in out[m["key"]]["create"] and not out[m["key"]]["create"]["code"]:
                out[m["key"]]["create"]["code"] = m.get("code") or ""
        else:
            raise lib.LibraryError(422, f"{m['key']}: choose item_id, create or skip")
    if missing:
        raise lib.LibraryError(409, "choose a cost item, create one, or skip for: " + ", ".join(missing))
    return out


def _remember_aliases(chosen: dict, by_key: dict, *, by: str = "") -> None:
    """A row the person matched to an item of another name: that name becomes the item's alias, as the cost import's
    "Use this item" does, so the next profile or price list carrying it is a confident match."""
    import costbook
    book = costbook.load()
    for key, d in chosen.items():
        row, item = by_key.get(key) or {}, (book.get("items") or {}).get(str(d.get("item_id") or ""))
        name = str(row.get("name") or "").strip()
        if not item or not name or row.get("status") == "matched":
            continue
        aliases = [str(a) for a in item.get("aliases") or []]
        if name.lower() == str(item.get("name") or "").lower() or name.lower() in (a.lower() for a in aliases):
            continue
        fields = {k: v for k, v in item.items() if k in costbook.FIELDS["items"]}
        costbook.put("items", item["id"], {**fields, "aliases": aliases + [name]}, by=by)


def apply_import(plan: dict, *, by: str = "", assemblies_allowed: bool = True, materials: dict | None = None,
                 can_create_items: bool = False) -> dict:
    """Write a plan: material decisions first (validated as a whole), then conditions upserted by trade + tag with their
    matched material rows, then assemblies created when no assembly of that name exists. Nothing is deleted."""
    import costbook
    chosen = resolve_materials(plan, materials, can_create=can_create_items)
    counts = {"conditions_created": 0, "conditions_updated": 0, "conditions_unchanged": 0, "assemblies_created": 0,
              "assemblies_existing": 0, "assemblies_not_allowed": 0, "materials_matched": 0, "materials_created": 0,
              "materials_skipped": 0}
    item_for = {}
    for key, d in chosen.items():
        if d.get("skip"):
            counts["materials_skipped"] += 1
        elif d.get("create"):
            new_id = lib._new_id()
            costbook.put("items", new_id, {**d["create"], "category": "material"}, by=by)
            item_for[key] = new_id
            counts["materials_created"] += 1
        else:
            item_for[key] = d["item_id"]
            counts["materials_matched"] += 1
    by_key = {m["key"]: m for m in plan.get("materials") or []}
    _remember_aliases(chosen, by_key, by=by)
    for row in plan["conditions"]:
        entry = dict(row["entry"])
        rows = [r for k in row.get("materials") or [] if k in item_for and (r := _buildup_row(by_key[k], item_for[k]))]
        if rows:
            entry["pricing"] = {"kind": "buildup", "rows": rows}
        _entry, action = conditions.save(entry, by=by)
        counts[f"conditions_{action}"] += 1
    for row in plan["assemblies"]:
        if row["action"] == "exists":
            counts["assemblies_existing"] += 1
        elif not assemblies_allowed:
            counts["assemblies_not_allowed"] += 1
        else:
            lib.save_template("assembly", row["body"], by=by)
            counts["assemblies_created"] += 1
    return counts


def build_profile(name: str = "") -> dict:
    """The company library as a v1 profile: conditions as condition templates, assembly templates as the assembly
    library (components that are a plain basis / coverage rule; formula components are left out and counted)."""
    templates = []
    for e in conditions.list_entries():
        look = e.get("look") or {}
        params = e.get("params") or {}
        t = {"finish_tag": e["tag"], "name": e.get("name") or e["tag"], "trade": e["trade"], "measure_kind": e["measure_kind"],
             **{k: look[k] for k in ("color", "fill", "hatch") if look.get(k)},
             **{k: params[k] for k in ("height_ft", "thickness_in", "depth_ft") if k in params},
             **{k: e[k] for k in ("rise_ft", "drop_ft") if e.get(k)},
             **({"pitch_rise": e["pitch_rise"]} if e.get("pitch_rise") else {}),
             "waste_pct": round(float((e.get("pricing") or {}).get("waste_pct") or 0) * 100, 4), "materials": []}
        templates.append(t)
    assemblies, left_out = [], 0
    for a in lib.list_templates("assembly"):
        if a.get("builtin"):
            continue
        items = []
        for c in a.get("components") or []:
            basis = BASIS_OUT.get(c.get("basis"))
            cov = c.get("coverage")
            if basis is None or not cov:
                left_out += 1
                continue
            items.append({"name": c.get("item") or "", "unit": c.get("unit") or "", "per": cov, "basis": basis, "round": True,
                          "note": c.get("spec") or "", **({"waste_pct": round(c["waste_pct"] * 100, 4)} if c.get("waste_pct") else {})})
        if items:
            assemblies.append({"id": a["id"], "name": a.get("name") or a["id"], "items": items})
    return {"schema": PROFILE_SCHEMA, "app": "opentakeoff-premium", "created": datetime.now(timezone.utc).isoformat(),
            **({"name": name} if name else {}), "condition_templates": templates, "material_library": [],
            "assembly_library": assemblies, "premium_export": {"assembly_components_left_out": left_out,
                                                               "prices": "never exported: they stay in the company cost library"}}
