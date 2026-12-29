"""Company setup — the ONE model behind the setup sheets, the dashboard Setup checklist, the sidebar's "Finish setup"
count and Library › Setup (redesign v2 §2, docs/ui-rewrite/redesign-v2.md).

Before this there were three progress counters with three step lists (the setup dialog's "1 of 6", the sidebar's
"5 steps left", Library's "2 of 5 / Ready"), and two of them called work done that was not: Letterhead "Ready" with no
logo or address, labor "Saved" with no labor rate (UX audit area 1 #1, area 2 #2–#3). Here every sheet and every
checklist item is decided from the company's real data — settings, the cost library, the condition library, the
projects — and only from that. The admin's own "saved" / "skipped" marks decide nothing about done; they only say
where the flow resumes and what was put off.

    GET    /api/company/setup                 admin: sheets (status per G-001…G-010), checklist, counts, where to resume
    POST   /api/company/setup/progress        admin: {sheet, action: "saved" | "skipped" | "visit"} → the same view
    POST   /api/company/setup/checklist       admin: {dismissed: bool} — hide / show the dashboard checklist
    POST   /api/company/setup/sample-kit      admin: {trades: [...]} — add the labeled sample price kit per trade
    DELETE /api/company/setup/sample-kit      admin: remove sample prices nobody has replaced
    GET    /api/company/setup/trade-preview   any seat: what each trade sets up (measures, tools, AI takeoffs, starters)
    POST   /api/company/setup/markup-example  any seat: the real markup engine on a $10,000 cost with the given markups

Sample prices are fictional examples so a new company can see a priced estimate before its own list is in. Each is a
cost item marked ``sample`` (costbook.normalize): the estimate line says so, and readiness blocks a client document
while any line still uses one ("sample_prices"). Typing a price over a sample makes it the company's own.
"""
from __future__ import annotations

import hashlib
import math
from datetime import datetime, timezone

from fastapi import APIRouter, Depends, HTTPException, Request

from deps import current_user, is_real_manager, require_auth

router = APIRouter(dependencies=[Depends(require_auth)])

SHEETS = ("company", "trades", "cost_data", "import", "conditions", "labor", "markups", "proposal", "team", "first_bid")
# Sheets and checklist items offered only in a hosted workspace (hosted_workspace.py): the Team sheet (seats, roles,
# "Invite your team") is not shown, and not counted, in the app on someone's own computer. Saved team answers are kept.
HOSTED_ONLY = frozenset({"team"})
SAMPLE_VENDOR = "Sample price — replace with yours"
SAMPLE_PROJECTS = {"demo-tour"}

# ── sample price kits ──────────────────────────────────────────────────────────────────────────────────────────────
# Fictional example prices, one small kit per catalog trade: (code, name, unit, material cost, labor cost, waste %).
# None = no item of that kind. Not a quote, not regional, not any vendor's price: they exist so a new company sees a
# priced estimate end to end, and every one is labeled sample until the company replaces it.
SAMPLE_KITS: dict[str, tuple[tuple, ...]] = {
    "flooring": (("FLR-1", "Carpet tile", "sy", 28.00, 7.50, 5), ("FLR-2", "Luxury vinyl tile", "sf", 4.25, 2.25, 7),
                 ("FLR-3", "Rubber base, 4 in", "lf", 2.25, 1.75, 5)),
    "drywall": (("DRY-1", "Gypsum board, 5/8 in, one side", "sf", 0.65, 1.10, 10),
                ("DRY-2", "Metal stud framing, 3-5/8 in", "sf", 1.20, 1.60, 5),
                ("DRY-3", "Tape and finish, level 4", "sf", 0.10, 0.85, 0)),
    "paint": (("PNT-1", "Wall paint, two coats", "sf", 0.22, 0.65, 5), ("PNT-2", "Door and frame, painted", "ea", 18.00, 55.00, 0),
              ("PNT-3", "Ceiling paint", "sf", 0.18, 0.55, 5)),
    "acoustical ceiling": (("ACT-1", "2x2 ceiling tile and grid", "sf", 2.40, 1.80, 5), ("ACT-2", "Wall angle", "lf", 0.60, 0.90, 5)),
    "wall covering": (("WC-1", "Vinyl wall covering, type II", "sf", 1.60, 1.20, 10),),
    "doors and windows": (("DR-1", "Hollow metal frame", "ea", 260.00, 120.00, 0), ("DR-2", "Wood door, flush", "ea", 340.00, 95.00, 0),
                          ("DR-3", "Door hardware set", "ea", 450.00, 85.00, 0)),
    "casework": (("CW-1", "Base cabinet, plastic laminate", "lf", 210.00, 45.00, 0), ("CW-2", "Upper cabinet", "lf", 160.00, 40.00, 0),
                 ("CW-3", "Solid surface countertop", "lf", 95.00, 30.00, 0)),
    "wood base": (("FC-1", "Wood base", "lf", 3.20, 2.40, 10), ("FC-2", "Door casing, both sides", "ea", 38.00, 45.00, 5)),
    "roofing": (("RF-1", "TPO membrane, 60 mil", "sf", 2.10, 1.90, 10), ("RF-2", "Polyiso roof insulation", "sf", 1.40, 0.45, 5),
                ("RF-3", "Metal edge flashing", "lf", 9.00, 6.50, 5)),
    "waterproofing": (("WP-1", "Batt insulation, R-19", "sf", 0.75, 0.45, 5), ("WP-2", "Fluid-applied air barrier", "sf", 1.80, 1.40, 5),
                      ("WP-3", "Joint sealant", "lf", 0.60, 2.20, 5)),
    "concrete": (("CN-1", "Ready-mix concrete, 4000 psi", "cy", 165.00, None, 5), ("CN-2", "Place and finish slab", "sf", None, 1.85, 0),
                 ("CN-3", "Reinforcing steel, #4", "lb", 0.95, 0.55, 5)),
    "masonry": (("MS-1", "CMU wall, 8 in", "sf", 4.20, 9.50, 5), ("MS-2", "Face brick", "sf", 7.50, 14.00, 5)),
    "structural steel": (("ST-1", "Steel beam, erected", "ton", 2400.00, 1100.00, 0), ("ST-2", "Steel column", "ea", 850.00, 400.00, 0)),
    "carpentry": (("RC-1", "Wood stud wall, 2x6", "sf", 2.60, 3.20, 10), ("RC-2", "Plywood sheathing", "sf", 1.35, 0.85, 10),
                  ("RC-3", "Wood blocking", "lf", 1.10, 1.80, 10)),
    "electrical": (("EL-1", "Duplex receptacle", "ea", 14.00, 48.00, 0), ("EL-2", "2x4 LED troffer", "ea", 140.00, 85.00, 0),
                   ("EL-3", "EMT conduit, 3/4 in", "lf", 1.40, 4.80, 5)),
    "low voltage": (("LV-1", "Cat 6 data drop", "ea", 65.00, 110.00, 0), ("LV-2", "Card reader", "ea", 420.00, 180.00, 0)),
    "fire alarm": (("FA-1", "Smoke detector", "ea", 55.00, 70.00, 0), ("FA-2", "Horn strobe", "ea", 85.00, 75.00, 0),
                   ("FA-3", "Manual pull station", "ea", 70.00, 60.00, 0)),
    "plumbing": (("PL-1", "Water closet, floor mounted", "ea", 420.00, 310.00, 0), ("PL-2", "Lavatory, wall hung", "ea", 380.00, 280.00, 0),
                 ("PL-3", "Copper pipe, 3/4 in", "lf", 9.50, 14.00, 5)),
    "mechanical": (("MC-1", "Supply diffuser, 24x24", "ea", 85.00, 65.00, 0), ("MC-2", "Galvanized ductwork", "lb", 3.40, 5.60, 5),
                   ("MC-3", "VAV terminal unit", "ea", 1600.00, 450.00, 0)),
    "fire sprinkler": (("FS-1", "Sprinkler head, pendent", "ea", 22.00, 60.00, 0), ("FS-2", "Sprinkler pipe, 1 in", "lf", 6.50, 12.00, 5)),
    "sitework": (("SW-1", "Asphalt paving, 3 in", "sf", 2.80, 1.20, 5), ("SW-2", "Concrete curb", "lf", 14.00, 12.00, 5),
                 ("SW-3", "Excavation", "cy", None, 9.50, 0)),
    "landscaping": (("LS-1", "Sod", "sf", 0.55, 0.45, 5), ("LS-2", "Shrub, 5 gal", "ea", 28.00, 22.00, 0),
                    ("LS-3", "Irrigation, spray zone", "sf", 0.65, 0.85, 5)),
    "glazing": (("GL-1", "Aluminum storefront", "sf", 48.00, 22.00, 3), ("GL-2", "Insulated glass unit", "sf", 28.00, 9.00, 3)),
    "specialties": (("SP-1", "Toilet partition, compartment", "ea", 950.00, 220.00, 0), ("SP-2", "Grab bar", "ea", 45.00, 40.00, 0),
                    ("SP-3", "Fire extinguisher cabinet", "ea", 160.00, 70.00, 0)),
}

# What the fixed AI takeoffs (trade_catalog.PROCEDURE_TRADES) suggest, in the words the Trades sheet shows.
PROCEDURE_LABELS = {
    "floors": "Floor finishes, room by room", "walls": "Wall finishes", "framing": "Partition framing",
    "ceilings": "Ceiling areas", "paint": "Painted surfaces", "doors_windows": "Doors, frames and windows from the schedules",
    "glazing": "Glazed openings", "electrical": "Electrical devices and fixtures", "low_voltage": "Low-voltage devices",
    "plumbing_fixtures": "Plumbing fixtures", "plumbing_piping": "Plumbing pipe runs", "mechanical": "Mechanical equipment",
    "hvac_ductwork": "Duct runs", "fire_alarm": "Fire alarm devices", "fire_sprinkler": "Sprinkler heads",
    "roofing": "Roof areas", "concrete": "Slabs and footings", "masonry": "Masonry walls", "steel": "Steel members",
    "insulation": "Insulation areas", "waterproofing": "Waterproofing areas", "casework": "Casework runs",
    "specialties": "Specialty items", "signage": "Signage", "site": "Site areas and runs", "landscaping": "Planting areas",
}
_UNIT_MEASURE = {"sf": "area", "sy": "area", "sq": "area", "lf": "linear", "ea": "count", "cy": "volume", "ton": "count", "lb": "count"}


def _now() -> str:
    return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def _admin(request: Request) -> dict:
    user = current_user(request)   # 401 before 403 for a signed-out caller
    if not is_real_manager(request):
        raise HTTPException(status_code=403, detail="company admins only")
    return user


def sample_item_id(trade: str, code: str, category: str) -> str:
    return "sample" + hashlib.sha256(f"{trade}|{code}|{category}".encode()).hexdigest()[:12]


def kit_rows(trade: str) -> list[dict]:
    """The cost items a trade's sample kit adds: a material item and its labor twin per line (same code)."""
    out = []
    for code, name, unit, material, labor, waste in SAMPLE_KITS.get(trade, ()):
        for category, cost in (("material", material), ("labor", labor)):
            if cost is None:
                continue
            out.append({"id": sample_item_id(trade, code, category), "name": name if category == "material" else f"{name} labor",
                        "code": code, "category": category, "unit": unit, "unit_cost": cost,
                        "suggested_waste": waste if category == "material" else 0, "vendor": SAMPLE_VENDOR, "sample": True})
    return out


def kit_codes() -> dict[str, str]:
    """Code prefix → trade, so "make conditions" files a sample item under its trade without asking."""
    return {code.split("-")[0]: trade for trade, rows in SAMPLE_KITS.items() for code, *_ in rows}


def install_kit(trades: list[str]) -> dict:
    """Add the sample kit of each named catalog trade. Idempotent: a kit already in (or a row the company has since
    priced itself) is left as it is."""
    import costbook
    import trade_catalog
    added, kept, unknown = 0, 0, []
    book = costbook.load()
    for raw in trades or []:
        t = trade_catalog.find(raw)
        if t is None or t.id not in SAMPLE_KITS:
            unknown.append(str(raw))
            continue
        for row in kit_rows(t.id):
            if row["id"] in book["items"]:
                kept += 1
                continue
            costbook.put("items", row["id"], row)
            added += 1
    return {"added": added, "kept": kept, "no_kit": unknown}


def remove_samples() -> dict:
    """Delete every cost item still marked sample. Items the company re-priced are no longer samples and stay."""
    import costbook
    book = costbook.load()
    ids = [i for i, row in book["items"].items() if row.get("sample")]
    removed = 0
    for item_id in ids:
        try:
            costbook.delete("items", item_id)
            removed += 1
        except Exception:  # noqa: BLE001 - a row another seat removed first is already gone
            continue
    return {"removed": removed}


# ── the one setup model ────────────────────────────────────────────────────────────────────────────────────────────

def demo_samples(s: dict | None = None) -> bool:
    """Whether this workspace offers the sample price kits: a demo setting (company setting demo_sample_prices "on", or
    OTP_DEMO_SAMPLE_PRICES=1 for the server). Off by default: a real customer imports its own price list."""
    import os
    if os.environ.get("OTP_DEMO_SAMPLE_PRICES", "").strip().lower() in ("1", "on", "true", "yes"):
        return True
    if s is None:
        import settings as settings_mod
        s = settings_mod.get_settings()
    return str(s.get("demo_sample_prices") or "off") == "on"


def _text(v) -> str:
    return str(v or "").strip()


def facts() -> dict:
    """Everything the setup sheets and checklist decide from, read from the company's real data."""
    import settings as settings_mod
    s = settings_mod.get_settings()
    out = {"settings": s}
    try:
        import costbook
        book = costbook.load()
        items = list(book["items"].values())
    except Exception:  # noqa: BLE001 - an unreadable library reads as empty here; Library says why
        book, items = {"labor_classes": {}, "items": {}}, []
    priced = [i for i in items if i.get("unit_cost") not in (None, "")]
    out["items"] = len(items)
    out["priced_items"] = sum(1 for i in priced if not i.get("sample"))
    out["unpriced_items"] = len(items) - len(priced)
    out["sample_items"] = sum(1 for i in items if i.get("sample"))
    out["labor_classes"] = sum(1 for r in (book.get("labor_classes") or {}).values() if float(r.get("base_wage") or 0) > 0)
    out["labor_items"] = sum(1 for i in priced if i.get("category") == "labor" and not i.get("sample"))
    try:
        import condition_library
        out["conditions"] = len(condition_library.list_entries())
    except Exception:  # noqa: BLE001
        out["conditions"] = 0
    try:
        import store
        out["projects"] = sum(1 for p in store.list_projects()
                              if p.get("id") not in SAMPLE_PROJECTS and not p.get("archived") and not p.get("sample"))
    except Exception:  # noqa: BLE001
        out["projects"] = 0
    try:
        import config
        out["people"] = sum(1 for role in config.ROSTER.values() if role in ("estimator", "lead", "precon_manager"))
    except Exception:  # noqa: BLE001
        out["people"] = 1
    import hosted_workspace
    out["hosted_workspace"] = hosted_workspace.enabled()
    out.update(_ai_facts(out["projects"]))
    out["saved_markups"] = sorted(k for k in settings_mod.MARKUP_DEFAULTS if settings_mod.saved_value(k) is not None)
    out["markups_saved"] = bool(out["saved_markups"])
    # whether the company chose a time zone (the default is Eastern): More settings presets only what the region settles
    out["time_zone_saved"] = settings_mod.saved_value("time_zone") is not None
    out["default_markups"] = default_markups(out["settings"])
    return out


# the markups a new estimate starts with, in the order they are said (settings DEFAULTS "default_*"); a rate of 0 is said
# only for tax ("no sales tax"): a new company's estimates carry 30% / 30% margins and 2% freight before anyone sets them
_SAID_MARKUPS = (("labor_margin_pct", "labor margin"), ("material_margin_pct", "material margin"), ("overhead_pct", "overhead"),
                 ("profit_pct", "profit"), ("contingency_pct", "contingency"), ("bond_pct", "bond"),
                 ("freight_rate_pct", "freight"), ("tax_rate_pct", "sales tax"))


def default_markups(s: dict) -> dict:
    """{field: percent} of the markups a new estimate starts with: every rate that adds something, and tax always."""
    out = {}
    for field, _ in _SAID_MARKUPS:
        try:
            v = float(s.get("default_" + field) or 0)
        except (TypeError, ValueError):
            v = 0.0
        if v or field == "tax_rate_pct":
            out[field] = round(v, 4)
    return out


def default_markups_words(d: dict) -> str:
    """"Using the default markups: 30% labor margin, 30% material margin, 2% freight, no sales tax"."""
    pct = lambda v: f"{v:g}%"  # noqa: E731
    parts = [f"{pct(d[f])} {name}" if d.get(f) else f"no {name}" for f, name in _SAID_MARKUPS if f in d]
    return "Using the default markups: " + ", ".join(parts)


def _ai_facts(has_projects: int) -> dict:
    """What the AI steps decide from, all from state the app already holds (never asks the platform beyond the card answer
    the app already caches for a minute): signed in to Kentucky AI, a card on file, a plan set the Plan Indexer has read
    (a project's index/plan_indexer.json holds a "ready" set), a drawing model run (index/plan_models/<kind>.json).
    ``ai`` is False when the Marketplace is closed or Kentucky AI is not offered: the steps are then not shown."""
    out = {"ai": False, "ai_signed_in": False, "ai_card": False, "ai_card_pages": 0, "ai_indexed": False, "ai_models": False,
           "ai_project": ""}
    try:
        import ka_account
        import kentucky_ai
        if not (kentucky_ai.marketplace_open() and ka_account.available()):
            return out
        out["ai"] = True
        out["ai_signed_in"] = ka_account.signed_in()
        if out["ai_signed_in"]:
            bill = ka_account.billing() or {}
            out["ai_card"] = bill.get("card_on_file") is True
            pages = ka_account.free_pages_of(bill)   # billing.starter, else an older platform's first_set_free
            if pages:
                out["ai_card_pages"] = pages
    except Exception:  # noqa: BLE001 - not known: the steps read as not done, never an error
        return out
    try:
        import json
        import store
        from config import PROJECTS_DIR
        rows = [p for p in store.list_projects() if p.get("id") not in SAMPLE_PROJECTS and not p.get("archived") and not p.get("sample")]
        out["ai_project"] = str(rows[0].get("id") or "") if rows else ""
        for p in rows:
            idx = PROJECTS_DIR / str(p.get("id")) / "index"
            if not out["ai_models"] and any((idx / "plan_models").glob("*.json")):
                out["ai_models"] = True
            if not out["ai_indexed"]:
                try:
                    sets = (json.loads((idx / "plan_indexer.json").read_text()) or {}).get("sets") or {}
                    out["ai_indexed"] = any(isinstance(v, dict) and v.get("state") == "ready" for v in sets.values())
                except (OSError, ValueError, AttributeError):
                    pass
            if out["ai_indexed"] and out["ai_models"]:
                break
    except Exception:  # noqa: BLE001
        pass
    return out


def _team(s: dict) -> str:
    """The admin's own word on the team (Team sheet): "solo" = just me for now, "requested" = people were invited or
    seats requested. Visiting or saving the sheet with nobody added is neither (e2e P1-3)."""
    v = _text(s.get("setup_team"))
    return v if v in ("solo", "requested") else ""


def _letterhead(s: dict) -> tuple[bool, bool]:
    return bool(_text(s.get("company_logo"))), bool(_text(s.get("company_address")))


def _saved_steps(s: dict) -> set[str]:
    import settings as settings_mod
    raw = s.get("setup_steps") or []
    return {settings_mod.LEGACY_STEPS.get(x, x) for x in raw} & set(SHEETS)


def sheets(f: dict) -> list[dict]:
    """G-001…G-010 with a status mark each: done (the work is real), needs (something to fix, with a count),
    progress (started), none. ``skipped`` says the admin put it off; ``saved`` that they went through it."""
    s = f["settings"]
    saved, skipped = _saved_steps(s), set(s.get("setup_skipped") or []) & set(SHEETS)
    trades = [t for t in s.get("trades_in_scope") or [] if _text(t)]
    named = bool(_text(s.get("company_name")))
    letter = [bool(_text(s.get("company_logo"))), bool(_text(s.get("company_address")))]
    language = bool(_text(s.get("terms_text")) or s.get("standard_inclusions") or s.get("standard_exclusions"))
    rows = {
        "company": ("done" if named and s.get("company_region") else "progress" if named else "none", None,
                    "Name and region set" if named and s.get("company_region") else "Region not chosen" if named else ""),
        "trades": ("done" if trades else "none", None, f"{len(trades)} trade{'' if len(trades) == 1 else 's'}" if trades else ""),
        "cost_data": ("needs" if f["sample_items"] else "done" if f["priced_items"] else "progress" if "cost_data" in saved else "none",
                      f["sample_items"] or None,
                      f"{f['sample_items']} sample price{'' if f['sample_items'] == 1 else 's'} in use" if f["sample_items"]
                      else f"{f['priced_items']} of your prices" if f["priced_items"] else ""),
        "import": ("done" if f["priced_items"] else "none", None, f"{f['priced_items']} priced items" if f["priced_items"] else ""),
        "conditions": ("done" if f["conditions"] else "none", None, f"{f['conditions']} conditions" if f["conditions"] else ""),
        "labor": ("done" if f["labor_classes"] else "none", None,
                  f"{f['labor_classes']} labor rate{'' if f['labor_classes'] == 1 else 's'}" if f["labor_classes"]
                  else "No labor rate yet"),
        # never saved: the defaults price every estimate all the same, so the sheet says they are in use (retest
        # 2026-12-16: "Set markups and tax" read To do while 30% / 30% / 2% applied in the bid total)
        "markups": ("done" if f["markups_saved"] or "markups" in saved else "progress", None,
                    "" if f["markups_saved"] or "markups" in saved else default_markups_words(f.get("default_markups") or {})),
        "proposal": ("done" if all(letter) else "progress" if any(letter) or language else "none", None,
                     "Logo and address set" if all(letter) else "Logo missing" if letter[1] else "Address missing" if letter[0] else ""),
        "team": ("done" if f["people"] > 1 or _team(s) else "none", None,
                 f"{f['people']} people" if f["people"] > 1 else "Just you for now" if _team(s) == "solo"
                 else "Invites requested" if _team(s) else ""),
        "first_bid": ("done" if f["projects"] else "none", None, f"{f['projects']} project{'' if f['projects'] == 1 else 's'}" if f["projects"] else ""),
    }
    return [{"id": sid, "status": rows[sid][0], "count": rows[sid][1], "detail": rows[sid][2],
             "saved": sid in saved, "skipped": sid in skipped and rows[sid][0] != "done"} for sid in shown_sheets(f)]


def shown_sheets(f: dict) -> tuple[str, ...]:
    """The sheets this workspace offers: all of SHEETS in a hosted workspace, without the Team sheet elsewhere."""
    return SHEETS if f.get("hosted_workspace") else tuple(x for x in SHEETS if x not in HOSTED_ONLY)


def checklist(f: dict) -> list[dict]:
    """The dashboard Setup checklist (and the sidebar count, and Library › Setup): an item is done only when the work
    is real. A sample kit still in use is its own item with the count to replace."""
    s = f["settings"]
    trades = [t for t in s.get("trades_in_scope") or [] if _text(t)]
    out = [
        {"id": "company", "label": "Company and region", "done": bool(_text(s.get("company_name")) and s.get("company_region")),
         "detail": "Sets currency, units and how tax is shown", "sheet": "company"},
        {"id": "trades", "label": "Pick the trades you bid", "done": bool(trades),
         "detail": f"{len(trades)} picked" if trades else "Nothing is preselected", "sheet": "trades"},
        {"id": "prices", "label": "Bring in your prices", "done": f["priced_items"] > 0,
         "detail": f"{f['priced_items']} priced items" if f["priced_items"] else "Import a price list or type your rates",
         "sheet": "cost_data"},
    ]
    if f["sample_items"]:
        out.append({"id": "samples", "label": f"Replace {f['sample_items']} sample price{'' if f['sample_items'] == 1 else 's'}",
                    "done": False, "count": f["sample_items"], "detail": "Sample prices hold every client document until replaced",
                    "sheet": "cost_data"})
    on_defaults = bool(f.get("default_markups")) and not (f["markups_saved"] or "markups" in _saved_steps(s))
    out += [
        {"id": "conditions", "label": "Make conditions from your items", "done": f["conditions"] > 0,
         "detail": f"{f['conditions']} conditions" if f["conditions"] else "One click per trade once prices are in", "sheet": "conditions"},
        {"id": "labor", "label": "Set labor rates", "done": bool(f["labor_classes"]),
         "detail": (f"Your list has {f['labor_items']} labor price{'' if f['labor_items'] == 1 else 's'}; a rate prices crews and hours"
                    if f["labor_items"] else "Wage and burden, or one blended rate"), "sheet": "labor"},
        {"id": "markups", "label": "Set markups and tax", "done": bool(f["markups_saved"] or "markups" in _saved_steps(s)),
         # what applies until they are set: the defaults, said with their numbers (the item links to the Markups sheet)
         "detail": default_markups_words(f["default_markups"]) if on_defaults else "Margins, tax, overhead, profit, bond",
         **({"defaults": f["default_markups"]} if on_defaults else {}), "sheet": "markups"},
        {"id": "letterhead", "label": {(True, False): "Letterhead: add your address", (False, True): "Letterhead: add your logo"}.get(
            _letterhead(s), "Letterhead: logo and address"),
         "done": all(_letterhead(s)),
         "detail": "Your address is set; the logo prints beside it" if _letterhead(s) == (False, True)
         else "Your logo is set; the address prints under it" if _letterhead(s) == (True, False) else "Printed on every proposal",
         "sheet": "proposal"},
        {"id": "team", "label": "Invite your team", "done": f["people"] > 1 or bool(_team(s)),
         "detail": "Estimators and reviewers, or say it is just you", "sheet": "team"},
        {"id": "first_bid", "label": "Start your first bid", "done": f["projects"] > 0,
         "detail": "Upload plans or open the sample project", "sheet": "first_bid"},
    ]
    if f.get("ai"):
        pid = f.get("ai_project") or ""
        out += [
            {"id": "ai_signin", "label": "Sign in to Kentucky AI", "done": bool(f["ai_signed_in"]),
             "detail": "Unlocks the Plan Indexer, drawing models and the Assistant", "sheet": "", "link": "/marketplace"},
            {"id": "ai_card", "label": "Add a card", "done": bool(f["ai_card"]),
             "detail": (f"First {f['ai_card_pages']} Plan Indexer pages free" if f["ai_card_pages"]
                        else "Turns on the Plan Indexer and drawing models"), "sheet": "", "link": "/marketplace", "action": "add_card"},
            {"id": "ai_index", "label": "Index a plan set", "done": bool(f["ai_indexed"]),
             "detail": "The Plan Indexer reads every sheet", "sheet": "", "link": f"/projects/{pid}" if pid else "/projects/start"},
            {"id": "ai_models", "label": "Run a drawing model", "done": bool(f["ai_models"]),
             "detail": "Finds doors, windows and walls on a sheet", "sheet": "", "link": f"/projects/{pid}/canvas" if pid else "/projects/start"},
        ]
    return out if f.get("hosted_workspace") else [i for i in out if i["id"] not in HOSTED_ONLY]


def view() -> dict:
    f = facts()
    s = f["settings"]
    sh = sheets(f)
    items = checklist(f)
    open_ids = [i["id"] for i in items if not i["done"]]
    resume = s.get("setup_sheet") if s.get("setup_sheet") in shown_sheets(f) else ""
    if not resume:
        resume = next((x["id"] for x in sh if x["status"] != "done" and not x["skipped"] and not x["saved"]), "first_bid")
    dismissed = str(s.get("setup_checklist") or "").startswith("dismissed")
    # ONE progress count (e2e P1-3): the checklist's items. The sidebar ("N steps left"), the setup header, the dashboard
    # checklist, Library › Setup and Settings › Company all show this, never their own count. A sheet ticks exactly
    # when its checklist item does (Import counts with "Bring in your prices"; Proposal is the letterhead).
    progress = {"done": sum(1 for i in items if i["done"]), "total": len(items), "left": len(open_ids)}
    return {
        "sheets": sh, "checklist": items, "open": open_ids, "resume": resume, "progress": progress,
        "saved_markups": f["saved_markups"],
        "time_zone_saved": bool(f.get("time_zone_saved")),
        "started": bool(_text(s.get("setup_done"))), "finished": str(s.get("setup_done") or "").startswith("20"),
        "dismissed": dismissed, "hosted_workspace": bool(f.get("hosted_workspace")),
        "counts": {k: f[k] for k in ("items", "priced_items", "unpriced_items", "sample_items", "labor_classes",
                                    "labor_items", "conditions", "projects", "people")},
        "kits": sorted(SAMPLE_KITS) if demo_samples(s) else [], "kit_codes": kit_codes(),
        "demo_samples": demo_samples(s),
        "unpriced_lines": "unpriced" if s.get("stub_mode") == "unpriced" else "placeholder",
    }


def open_items() -> list[str]:
    """The checklist items still open, as the sidebar counts them ([] once the admin dismissed the checklist)."""
    v = view()
    return [] if v["dismissed"] else v["open"]


def record(sheet: str, action: str) -> None:
    """Remember where the admin is and what they saved or skipped. The first record on a company that never set
    up also makes unknown prices "unpriced" (audit area 1 #12, area 3 S1: the $1 placeholder default made fake totals
    look real) unless the company had already chosen."""
    import settings as settings_mod
    if sheet not in SHEETS or action not in ("saved", "skipped", "visit"):
        raise HTTPException(status_code=422, detail="unknown setup sheet or action")
    s = settings_mod.get_settings()
    patch: dict = {"setup_sheet": sheet}
    saved = [x for x in (settings_mod.LEGACY_STEPS.get(y, y) for y in s.get("setup_steps") or []) if x in SHEETS]
    skipped = [x for x in s.get("setup_skipped") or [] if x in SHEETS]
    if action == "saved":
        patch["setup_steps"] = list(dict.fromkeys([*saved, sheet]))
        patch["setup_skipped"] = [x for x in skipped if x != sheet]
    elif action == "skipped":
        patch["setup_skipped"] = list(dict.fromkeys([*skipped, sheet]))
    if not _text(s.get("setup_done")):
        patch["setup_done"] = f"started {_now()}"
    if settings_mod.saved_value("stub_mode") is None:
        patch["stub_mode"] = "unpriced"
    if action != "visit" and sheet == "first_bid" and not str(s.get("setup_done") or "").startswith("20"):
        patch["setup_done"] = _now()
    settings_mod.update_settings(**patch)


# ── what a trade sets up ───────────────────────────────────────────────────────────────────────────────────────────

def trade_preview() -> dict:
    import assembly_starters
    import trade_catalog
    try:
        from suites.registry import catalog as suite_catalog
        suite_labels = {x.get("id") or x.get("name"): x.get("label") for x in suite_catalog()}
    except Exception:  # noqa: BLE001
        suite_labels = {}
    try:
        import condition_library
        entries = condition_library.list_entries()
    except Exception:  # noqa: BLE001
        entries = []
    starters = assembly_starters.catalog()
    out = {}
    for t in trade_catalog.TRADES:
        procs = [PROCEDURE_LABELS[p] for p, owners in trade_catalog.PROCEDURE_TRADES.items()
                 if t.id in owners and p in PROCEDURE_LABELS]
        kit = SAMPLE_KITS.get(t.id, ())
        # the catalog says what the trade measures (a roofer counts drains as well as measuring area and edges); a
        # sample price in another unit adds its measure
        measures = list(dict.fromkeys([*t.measures, *(_UNIT_MEASURE.get(row[2], "count") for row in kit)]))
        out[t.id] = {
            "label": t.label, "measures": measures,
            "tools": suite_labels.get(t.suite) or (t.suite.replace("_", " ").title() if t.suite else ""),
            "ai_takeoffs": procs,
            "starters": [x["name"] for x in starters if x.get("trade") == t.id or (t.id == "drywall" and x.get("trade") == "drywall")],
            "sample_items": [row[1] for row in kit],
            "conditions": sum(1 for e in entries if e.get("trade") == t.id),
        }
    return {"trades": out, "generic_ai": "Counts and linear runs, for every trade"}


# ── the markup stack on an example ─────────────────────────────────────────────────────────────────────────────────
_EXAMPLE_FIELDS = {"default_labor_margin_pct": ("labor_margin_pct", 95), "default_material_margin_pct": ("material_margin_pct", 95),
                   "default_tax_rate_pct": ("tax_rate_pct", 100), "default_freight_rate_pct": ("freight_rate_pct", 100),
                   "default_overhead_pct": ("overhead_pct", 100), "default_contingency_pct": ("contingency_pct", 100),
                   "default_profit_pct": ("profit_pct", 100), "default_bond_pct": ("bond_pct", 100),
                   "default_round_to": ("round_to", 1_000_000)}


def _num(v, hi) -> float:
    try:
        x = float(v)
    except (TypeError, ValueError):
        return 0.0
    return min(hi, x) if math.isfinite(x) and x > 0 else 0.0


def markup_example(body: dict) -> dict:
    """The bid the estimate engine (markup.rollup over markup.default_stack) gives a cost of material + labor with the
    given company markups. The same code an estimate prices with, so the example can never disagree with a bid."""
    import markup
    import settings as settings_mod
    from modules.estimator_guide.model import WorksheetModel
    s = settings_mod.get_settings()
    values = body.get("values") if isinstance(body.get("values"), dict) else {}
    fields = {}
    for key, (field, hi) in _EXAMPLE_FIELDS.items():
        fields[field] = _num(values[key] if key in values else s.get(key, 0), hi)
    material = _num(body.get("material", 6000), 1e9)
    labor = _num(body.get("labor", 4000), 1e9)
    method = values.get("pricing_method", s.get("pricing_method")) or "separate"
    if method == "installed":
        margin = _num(values.get("installed_margin_pct", s.get("installed_margin_pct")), 95)
        tax = _num(values.get("installed_tax_pct", s.get("installed_tax_pct")), 100)
        cost = material + labor
        bid = cost / (1 - margin / 100)
        steps = [{"id": "installed_margin", "name": "Installed margin", "kind": "margin", "rate_pct": margin,
                  "amount": round(bid - cost, 2), "total": round(bid, 2)},
                 {"id": "installed_tax", "name": "Tax on installed prices", "kind": "tax", "rate_pct": tax,
                  "amount": round(bid * tax / 100, 2), "total": round(bid * (1 + tax / 100), 2)}]
        total = bid * (1 + tax / 100)
        rounding = fields["round_to"]
        if rounding > 0 and total > 0:
            rounded = math.ceil(round(total, 2) / rounding - 1e-9) * rounding
            steps.append({"id": "round", "name": "Round up", "kind": "round", "round_to": rounding,
                          "amount": round(rounded - total, 2), "total": round(rounded, 2)})
            total = rounded
        total = round(total, 2)
        return {"method": "installed", "cost": round(cost, 2), "material": material, "labor": labor, "steps": steps,
                "bid_total": total, "margin_pct": round((total - cost) / total * 100, 1) if total else 0.0,
                "lm_margin_pct": round((bid - cost) / bid * 100, 1) if bid else 0.0}
    import settings as _s
    choices = {k: str(values.get(k, s.get(k)) or "") for k in ("tax_basis", "rounding_method")}
    model = WorksheetModel(project_id="setup-example", **fields,
                           **{k: v for k, v in choices.items() if v in _s.CHOICES[k]})
    out = markup.rollup(model, {"labor": labor, "material": material}, {"travel_cost": 0.0}, markup.default_stack(model, {}))
    keep = ("id", "name", "kind", "rate_pct", "round_to", "base", "amount", "total")
    steps = [{k: step[k] for k in keep if k in step} for step in out["markup_steps"]
             if step.get("rate_pct") or step.get("round_to") or step.get("amount")]
    return {"method": "separate", "cost": out["cost"], "material": material, "labor": labor, "steps": steps,
            "bid_total": out["bid_total"], "margin_pct": out["blended_margin_pct"], "lm_margin_pct": out["lm_margin_pct"]}


# ── routes ─────────────────────────────────────────────────────────────────────────────────────────────────────────

@router.get("/api/company/setup")
def get_setup(request: Request) -> dict:
    _admin(request)
    return view()


@router.post("/api/company/setup/progress")
def post_progress(body: dict, request: Request) -> dict:
    _admin(request)
    body = body or {}
    record(str(body.get("sheet") or ""), str(body.get("action") or ""))
    return view()


@router.post("/api/company/setup/checklist")
def post_checklist(body: dict, request: Request) -> dict:
    _admin(request)
    import settings as settings_mod
    settings_mod.update_settings(setup_checklist=f"dismissed {_now()}" if (body or {}).get("dismissed") else "")
    return view()


@router.post("/api/company/setup/sample-kit")
def post_sample_kit(body: dict, request: Request) -> dict:
    _admin(request)
    trades = (body or {}).get("trades")
    if not isinstance(trades, list) or not trades or len(trades) > 64:
        raise HTTPException(status_code=422, detail="name the trades whose sample prices to add")
    if not demo_samples():
        raise HTTPException(status_code=403, detail="sample prices are for demo workspaces; import your price list")
    out = install_kit([str(t) for t in trades])
    return {**out, "setup": view()}


@router.delete("/api/company/setup/sample-kit")
def delete_sample_kit(request: Request) -> dict:
    _admin(request)
    return {**remove_samples(), "setup": view()}


@router.get("/api/company/setup/trade-preview")
def get_trade_preview(_: None = Depends(require_auth)) -> dict:
    return trade_preview()


@router.post("/api/company/setup/markup-example")
def post_markup_example(body: dict, _: None = Depends(require_auth)) -> dict:
    return markup_example(body or {})
