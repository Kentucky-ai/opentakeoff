"""Vendor RFQ builder — deterministic, and editable after the fact.

Routing (from the company's own vendor directory, workspace/vendors.yaml):
  • FINISHES + base  -> grouped by manufacturer -> that manufacturer's REP.
  • SUNDRIES / consumables / setting materials (adhesives, thinsets, mortars, grouts,
    primers, sealers, self-levelers, prep, transitions, tackstrip, shims, powders,
    moisture mitigation, membranes) -> ONE sundries vendor.

Each draft is a fully-populated, ready-to-send email: project header (name/address/
architect/plan date), the grouped materials WITH the takeoff's order quantities, and
an explicit ask for accompanying / setting materials — NEVER assumed.

Quantities come from `model.estimate_lines` — the same exploded build-up the PO and the
bid sheet book, so a rep is quoting the quantity the company will actually order. The join is
made LINE BY LINE (a product claims the specific estimate lines that are its own), so a
finish taken off on two scopes — a tile floor and the same tile on a toilet wet wall —
carries one summed quantity, and no line is counted twice. A product whose role is blank
(the schedule mints them that way) still matches on the tag alone; before that fallback
existed every finish on the RFQ read "quantity to follow" while the number sat in the
build-up. A line the takeoff genuinely can't answer for asks for a UNIT PRICE instead —
quotable today, and what the estimator needs back anyway.

Nothing is silently dropped. Products belonging to an EXCLUDED scope item and blank
schedule rows are collected in `vendor_rfq.omitted` with the reason,
because a withheld item nobody mentions is a hole in the bid.

The estimator has the last word: `vendor_rfq.assignments` moves a line to a different
vendor (or drops it), and the *_overrides maps replace a draft's recipient, subject, or
body outright. Both survive a Rebuild — the engine re-derives the quantities and re-applies
the estimator's edits on top.
"""
from __future__ import annotations

import hashlib
import re

import yaml

import tenant_text as _tt
from pathlib import Path

import config
from modules.estimator_guide import identity
from modules.estimator_guide.model import VendorLineItem, VendorRFQ, WorksheetModel

# The customer's own vendor directory (workspace/vendors.yaml); the tenant starts with
# none. Resolved at call time so a workspace set after import is honoured; tests may pin
# a file here instead.
VENDORS_FILE: Path | None = None


def _vendors_file() -> Path:
    return VENDORS_FILE or Path(config.WORKSPACE_DIR) / "vendors.yaml"
_DEFAULT_SUNDRIES = {"name": "Sundries vendor (assign)", "email": ""}
_DEFAULT_REP = {"name": "Manufacturer rep (assign)", "email": ""}

SUNDRY_ROLES = {"adhesive", "primer", "self_leveler", "moisture_barrier", "membrane", "transition"}
SUNDRY_KEYWORDS = (
    "thinset", "mortar", "grout", "adhesive", "primer", "sealer", "self-level", "self level",
    "leveler", "underlayment", "moisture", "mitigation", "membrane", "tackstrip", "tack strip",
    "tack-strip", "shim", "powder", "patch", "skim", "setting", "crack",
)
# A product whose name leads with a FINISH noun is the actual flooring product — NEVER a
# sundry, even if its name also mentions a setting material (e.g. "Porcelain Tile, Charcoal
# GROUT" must NOT route to the sundries vendor — it sells consumables, not finishes). Role in
# SUNDRY_ROLES still wins first, so "tile adhesive" (role=adhesive) stays a sundry.
_FINISH_NOUNS = (
    "tile", "carpet", "lvt", "lvp", "luxury vinyl", "vinyl plank", "vinyl tile", "vct",
    "sheet vinyl", "hardwood", "wood floor", "wood plank", "engineered wood", "terrazzo",
    "stone", "porcelain", "ceramic", "resilient", "epoxy floor", "polished concrete",
    "walk-off", "walk off", "rubber base", "vinyl base", "cove base", "wall base", "rubber floor",
)
# Which build-up row a product's blank role should claim, in precedence order. A tag with
# both a base row and a trim row (porcelain tile base + its metal edge cap) resolves to
# ONE of them — summing 15 sf of tile with 4 lf of trim would be nonsense — and the other
# is swept up as its own line so nothing goes missing.
PRIMARY_ROLE_ORDER = ("finish", "base", "transition", "trim")


def _norm(s: str) -> str:
    return re.sub(r"\s+", " ", (s or "").strip().lower())


def load_vendors() -> tuple[dict, dict, dict]:
    f = _vendors_file()
    if f.exists():
        data = yaml.safe_load(f.read_text()) or {}
        return (
            (data.get("reps") or {}),
            (data.get("default_rep") or _DEFAULT_REP),
            (data.get("sundries") or _DEFAULT_SUNDRIES),
        )
    return {}, _DEFAULT_REP, _DEFAULT_SUNDRIES


def vendor_directory() -> dict:
    """Every vendor the company sends RFQs to, one entry per account rep, with the
    manufacturer keys that route to them and the rest of their people. The team reads it
    on the RFQ tab so nobody hunts through a mailbox for an address."""
    reps, _default, sundries = load_vendors()
    by_rep: dict[str, dict] = {}
    for key, v in reps.items():
        if not isinstance(v, dict) or not (v.get("email") or "").strip():
            continue
        who = v["email"].strip().lower()
        e = by_rep.setdefault(who, {"name": v.get("name", ""), "email": v["email"].strip(),
                                    "routes": [], "contacts": []})
        e["routes"].append(str(key))
        seen = {c["email"].lower() for c in e["contacts"]} | {who}
        for c in v.get("contacts") or []:
            if isinstance(c, dict) and c.get("email") and c["email"].lower() not in seen:
                e["contacts"].append({"name": c.get("name", ""), "email": c["email"],
                                      "note": c.get("note", "")})
                seen.add(c["email"].lower())
    unassigned = sorted(str(k) for k, v in reps.items()
                        if isinstance(v, dict) and not (v.get("email") or "").strip())
    return {
        "sundries": {"name": sundries.get("name", ""), "email": sundries.get("email", "")},
        "vendors": sorted(by_rep.values(), key=lambda e: e["name"].lower()),
        "unassigned": unassigned,
    }


_PRIMARY_ROLES = {"finish", "base", "material"}   # a condition's main line, never a sundry by name alone
_SAMPLE_SUPPLIER = re.compile(r"sample price", re.I)


def _library_suppliers() -> dict[str, str]:
    """{normalized item name or code: supplier} from the company cost library, so a line the library prices goes to the
    supplier the company named on that item (test 2026-11-21 ISSUE-04: carpet with supplier "Test Flooring Supply" was
    sent to "Manufacturer rep (assign)"). Sample-price placeholders and blanks name nobody. {} on any failure."""
    try:
        import costbook
        out: dict[str, str] = {}
        for it in (costbook.load().get("items") or {}).values():
            v = str(it.get("vendor") or "").strip()
            if not v or _SAMPLE_SUPPLIER.search(v):
                continue
            for k in (it.get("name"), it.get("code"), *(it.get("aliases") or [])):
                if k:
                    out.setdefault(_norm(str(k)), v)
        return out
    except Exception:  # noqa: BLE001 - routing by supplier is a convenience; the assign group still catches the line
        return {}


def _supplier_vendor(name: str) -> dict:
    """The vendor record for a library supplier: its Contacts email when the company has it, else blank to fill in."""
    try:
        import contacts
        for c in contacts.directory().get("companies") or []:
            if _norm(c.get("name") or "") == _norm(name):
                email = next((p.get("email") for p in c.get("people") or [] if p.get("email")), "")
                return {"name": c.get("name") or name, "email": email or ""}
    except Exception:  # noqa: BLE001
        pass
    return {"name": name, "email": ""}


def _is_sundry(role: str, name: str) -> bool:
    blob = f"{name} {role}".lower()
    if role in SUNDRY_ROLES:
        return True                       # explicit sundry role (adhesive/primer/transition/…)
    if any(fn in blob for fn in _FINISH_NOUNS):
        return False                      # a real finish — its name may just mention a setting material
    return any(k in blob for k in SUNDRY_KEYWORDS)


def _rep_for(manufacturer: str, reps: dict, default_rep):
    """The named rep for a manufacturer, or `default_rep` (pass None to ask whether one
    exists at all — the routing needs to tell "a named rep carries this" apart from
    "nobody does")."""
    m = (manufacturer or "").lower()
    for key, v in reps.items():
        if key.lower() in m:
            return v
    return default_rep


def _group_key(manufacturer: str, named) -> str:
    """One email per VENDOR, not per manufacturer. One rep often carries both a tile line
    and a setting-material line; keying the group on the manufacturer sent that rep two
    separate RFQs for one job."""
    if named:
        who = (named.get("email") or named.get("name") or "").strip().lower()
        if who:
            return f"rep:{who}"
    return f"mfr:{(manufacturer or 'unassigned').strip().lower()}"


def _line_key(*parts: str) -> str:
    return hashlib.md5("|".join(p or "" for p in parts).encode(), usedforsecurity=False).hexdigest()[:12]


def _project_name(model: WorksheetModel) -> str:
    """The project's own name for a vendor email: the model's, else the project record's — never the internal id
    (redesign v2 audit: RFQs read "Project: county-eoc-20a187")."""
    if model.project_name:
        return model.project_name
    try:
        import store
        return str((store.get_project(model.project_id) or {}).get("name") or "").strip() or "this project"
    except Exception:  # noqa: BLE001 - a vendor email still goes out without the record
        return "this project"


def _header(model: WorksheetModel) -> str:
    pm = model.project_meta
    lines = [f"Project: {_project_name(model)}"]
    if pm.address:
        lines.append(f"Address: {pm.address}")
    if pm.architect:
        lines.append(f"Architect / design firm: {pm.architect}")
    if pm.plan_date:
        lines.append(f"Plan date: {pm.plan_date}")
    if pm.commission_no:
        lines.append(f"Commission no.: {pm.commission_no}")
    return "\n".join(lines)


# What a setting material DOES, in precedence order — the first rung a name hits wins,
# so "Tile Floor Sealer (grout joint sealer)" is a sealer and not a grout. Used only to
# fold a SPECIFIED consumable onto the build-up row that already buys it: the schedule
# names one grout, the build-up buys another, and a vendor asked to quote both reads it
# as the same grout twice. Sundries only, never a finish. Common trade names are listed
# explicitly because build-up rows are often written as product names that carry no
# generic word for the classifier to find.
_FUNCTIONS = (
    ("sealer", ("sealer", "impregnator", "penetrating seal")),
    ("membrane", ("membrane", "crack isolation", "uncoupling", "waterproofing",
                  "mapelastic", "aquadefense", "mapeguard")),
    ("joint filler", ("joint filler", "movement joint", "control joint")),
    ("sealant", ("caulk", "keracaulk", "mapesil", "silicone sealant")),
    ("grout", ("grout", "ultracolor", "keracolor", "kerapoxy")),
    ("mortar", ("mortar", "thinset", "thin-set", "thin set", "dry-set", "dryset",
                "keraflex", "kerabond", "ultraflex", "granirapid", "keralastic")),
    ("prep", ("patching", "underlayment", "skim", "self-level", "self level", "leveler",
              "leveller", "planiprep", "planipatch", "novoplan", "mapecem", "ultraplan")),
    ("adhesive", ("adhesive", "cove cement", "ultrabond")),
    ("primer", ("primer",)),
)
# A build-up row's ROLE is authoritative when its name says nothing — the recipe already
# classified it. Name keywords still win first (a row named "grout sealer" with role
# `sundry` is a sealer, not a sundry-shaped unknown).
_ROLE_FUNCTIONS = {
    "adhesive": "adhesive", "membrane": "membrane", "moisture_barrier": "membrane",
    "self_leveler": "prep", "primer": "primer", "sealant": "sealant",
}


def _function(name: str, role: str = "") -> str:
    blob = _norm(name)
    for fn, words in _FUNCTIONS:
        if any(w in blob for w in words):
            return fn
    return _ROLE_FUNCTIONS.get((role or "").lower(), "")


def _fold_specified(items: list[VendorLineItem]) -> list[VendorLineItem]:
    """Fold each SPECIFIED consumable onto the build-up row that performs the same
    function, so one function reads as one line: the row the company actually buys (it carries
    the order quantity), annotated with what the documents specified. Ambiguous by
    design — two build-up rows of one function (two grouts on a job) fold NOTHING and
    both lines stand, because guessing which one answers the spec is how a wrong
    product gets quoted."""
    buildup: dict[str, list[VendorLineItem]] = {}
    for it in items:
        if it.from_buildup:
            buildup.setdefault(_function(it.material, it.role), []).append(it)
    out: list[VendorLineItem] = []
    for it in items:
        fn = _function(it.material, it.role)
        host = buildup.get(fn) if not it.from_buildup else None
        if host and len(host) == 1 and fn:
            h = host[0]
            h.specified.append(f"{it.sku or it.material}{' [' + ', '.join(it.spec_refs) + ']' if it.spec_refs else ''}")
            h.not_stocked = h.not_stocked or it.not_stocked
            h.spec_refs = h.spec_refs or it.spec_refs
            continue
        out.append(it)
    return out


def _fmt_qty(qty: float | None, unit: str) -> str:
    """Order quantity as a rep reads it. Whole units stay whole (2 bag, not 2.0)."""
    if qty is None:
        return ""
    q = round(float(qty), 2)
    n = f"{int(q)}" if abs(q - round(q)) < 0.005 else f"{q:g}"
    return f"{n} {unit}".strip()


def _index_lines(model: WorksheetModel) -> tuple[list[dict], list[dict], set]:
    """Every buyable estimate line as a record, split install vs attic stock.

    Attic stock is kept apart so the maintenance material shows as its own figure on the
    vendor line instead of disappearing into the installed quantity. It's a different ask
    — same production run, cartoned, labelled — and a rep prices it knowing that.

    Also returns the scope ids that carry a measure, so a quantity-less consumable can be
    told apart from one hanging off a scope nobody has taken off yet.
    """
    live: set = set()
    for si in getattr(model, "scope_items", []) or []:
        m = getattr(si, "measure", None)
        if m and any(getattr(m, f, None) for f in ("area_sf", "perimeter_lf", "wall_sf", "joint_lf", "seam_lf", "count")):
            live.add(si.id)
    install: list[dict] = []
    attic: list[dict] = []
    for i, ln in enumerate(getattr(model, "estimate_lines", []) or []):
        if ln.role == "labor" or getattr(ln, "owner_furnished", False):
            continue
        rec = {
            "id": getattr(ln, "id", "") or f"el-{i}",
            "ntag": identity.ntag(ln.finish_tag),
            "role": (ln.role or "").lower(),
            "item": ln.item,
            "label": _norm(getattr(ln, "parent_item", "") or ln.item),
            "own_label": _norm(ln.item),
            "qty": ln.qty,
            "unit": ln.unit,
            "needs_qty": bool(getattr(ln, "needs_qty", False)),
            "scope": getattr(ln, "scope_item_ref", ""),
            "note": (ln.notes or [""])[0],
            "qty_note": getattr(ln, "qty_note", ""),
            "sundry": bool(getattr(ln, "sundry", False)),
            "base_qty": getattr(ln, "base_qty", None),
            "waste_pct": getattr(ln, "waste_pct", None),
            "ftype": (getattr(ln, "flooring_type", "") or "").lower(),
        }
        (attic if getattr(ln, "attic_stock", False) else install).append(rec)
    return install, attic, live


def _sum(recs: list[dict]) -> tuple[float | None, str, str]:
    """Sum matched lines into one order quantity. Mixed units never add — the first unit
    with a real number wins and only its own lines sum, because "15 sf + 4 lf" is not a
    quantity anybody can order against."""
    unit = next((r["unit"] for r in recs if r["qty"] is not None), "")
    same = [r for r in recs if r["qty"] is not None and r["unit"] == unit]
    if not same:
        return None, (recs[0]["unit"] if recs else ""), ""
    total = sum(r["qty"] for r in same)
    note = same[0]["qty_note"] if len(same) == 1 else ""
    return total, unit, note


MEASURED_UNITS = ("sf", "lf", "sy")


def _net(recs: list[dict], unit: str) -> tuple[float | None, float | None]:
    """(the measured quantity before waste, the one waste percent) of the lines an order quantity sums, when the order
    is in a measured unit and every line carries its base quantity; (None, None) otherwise (a gallon of adhesive has no
    net square feet to show)."""
    same = [r for r in recs if r["qty"] is not None and r["unit"] == unit]
    if not same or (unit or "").lower() not in MEASURED_UNITS or any(r.get("base_qty") is None for r in same):
        return None, None
    net = sum(float(r["base_qty"]) for r in same)
    pcts = {round(float(r.get("waste_pct") or 0), 4) for r in same}
    return net, (pcts.pop() if len(pcts) == 1 else None)


_CARPET = re.compile(r"\bcarpet|\bcpt\b|broadloom", re.I)


def _is_carpet(item, ftypes: set) -> bool:
    return any("carpet" in f for f in ftypes) or bool(_CARPET.search(f"{item.material} {item.sku} {item.finish_tag}"))


def _to_sy(item) -> None:
    """Carpet quoted in square yards (the company's RFQ preference): every square-foot figure on the line / 9."""
    if (item.unit or "").lower() != "sf":
        return
    for f in ("qty", "net_qty", "attic_qty"):
        v = getattr(item, f)
        if v is not None:
            setattr(item, f, round(float(v) / 9.0, 2))
    item.unit = "SY"


def _names(product, sku: str) -> set:
    return {
        _norm(product.name),
        _norm(f"{product.manufacturer} {product.name}"),
        _norm(f"{product.manufacturer} - {product.name}"),
        _norm(sku),
    } - {""}


def _match(product, sku: str, install: list[dict], extra_tags: set = frozenset()) -> list[dict]:
    """The estimate lines this product is the product FOR.

    Tag first (the identity the whole app resolves on), then the product's own label,
    then any DERIVED tag handed in by `_derived_tags` — which is how the same tile taken
    off a second time as "SPT-1 — Toilet Wet Wall" finds its way back to the SPT-1
    product that supplies it, instead of being swept up as an orphan and mailed to
    whoever the sweep guesses.
    """
    ntag = identity.ntag(product.finish_tag)
    role = (product.role or "").lower()
    names = _names(product, sku)
    tags = ({ntag} if ntag else set()) | set(extra_tags)
    tag_lines = [r for r in install if r["ntag"] in tags] if tags else []
    if role:
        keep = [r for r in tag_lines if r["role"] == role]
    else:
        # blank role (how the schedule mints products) — claim ONE role's rows, the most
        # primary one present, and leave the rest of the tag's rows to the sweep.
        chosen = next((pr for pr in PRIMARY_ROLE_ORDER if any(r["role"] == pr for r in tag_lines)), "")
        keep = [r for r in tag_lines if chosen and r["role"] == chosen]
    ids = {r["id"] for r in keep}
    for r in install:
        if r["id"] not in ids and (r["label"] in names or r["own_label"] in names):
            keep.append(r)
            ids.add(r["id"])
    return keep


def _derived_tags(products, install: list[dict]) -> dict[str, set]:
    """product ntag -> the DERIVED scope tags that belong to it.

    An estimator taking the same finish off a second surface names the scope for the
    surface — "SPT-1 — Toilet Wet Wall", "RB-1 (Corridor)" — and that tag has no product
    of its own. It belongs to the product whose tag it extends. Claimed only when exactly
    ONE product's tag prefixes it: two candidates is ambiguity, and the house rule is that
    the app asks rather than guesses which product a label means, so the line stays an
    orphan and is surfaced for routing instead of being silently attached.
    """
    own = {identity.ntag(p.finish_tag) for p in products if p.finish_tag}
    out: dict[str, set] = {}
    for line_tag in {r["ntag"] for r in install if r["ntag"]} - own:
        cands = [t for t in own if t and line_tag.startswith(t) and line_tag != t]
        if len(cands) == 1:
            out.setdefault(cands[0], set()).add(line_tag)
    return out


def _attic_for(matched: list[dict], names: set, attic: list[dict]) -> tuple[float | None, str, str]:
    labels = {r["label"] for r in matched} | {r["own_label"] for r in matched} | names
    tags_roles = {(r["ntag"], r["role"]) for r in matched}
    hits = [a for a in attic if a["label"] in labels or (a["ntag"], a["role"]) in tags_roles]
    qty, unit, _ = _sum(hits)
    return qty, unit, (hits[0]["note"] if hits else "")


def _split(it: VendorLineItem) -> None:
    """The order quantity in its parts, on the line itself: net (measured), waste (net x the waste %), and rounding
    (what whole cartons, rolls or sticks add on top). Waste and rounding stay None where they cannot be told apart
    (no net in the order's unit; lines at different waste percents leave the rounding unknown)."""
    it.waste_qty = it.rounding_qty = None
    if it.qty is None or it.net_qty is None:
        return
    qty, net = float(it.qty), float(it.net_qty)
    if it.waste_pct is None:
        it.waste_qty = round(max(0.0, qty - net), 2)
        return
    w = float(it.waste_pct)
    w = w / 100 if w > 1 else w        # estimate lines carry waste as a fraction (0.10 = 10%)
    waste = min(max(0.0, net * w), max(0.0, qty - net))
    it.waste_qty = round(waste, 2)
    it.rounding_qty = round(max(0.0, qty - net - waste), 2)


def _line(it: VendorLineItem, breakdown: bool = False) -> str:
    tag = f"{it.finish_tag}: " if it.finish_tag else ""
    spec = f" [{', '.join(it.spec_refs)}]" if it.spec_refs else ""
    of = "  (OWNER-FURNISHED — confirm if owner supplies; otherwise quote supporting materials)" if it.owner_furnished else ""
    # Prefer the full specified SKU (mfr · product · color · size) so the rep quotes
    # exactly what's on the schedule — same identity the bid sheet shows.
    if it.sku:
        body = f"{tag}{it.sku}"
    else:
        mfr, name = (it.manufacturer or "").strip(), (it.material or "").strip()
        # avoid "Mohawk Mohawk ..." when the product name already leads with the manufacturer
        prefix = "" if (mfr and name.lower().startswith(mfr.lower())) else (f"{mfr} " if mfr else "")
        body = f"{tag}{prefix}{name}"
    qty = _fmt_qty(it.qty, it.unit)
    # A line the takeoff genuinely can't answer for (a metal edge strip whose run isn't
    # drawn) still has to be USEFUL to a rep: ask for the unit price. "Quantity to
    # follow" on its own reads as an unfinished email; a unit price is quotable today
    # and is what the estimator needs back anyway.
    amount = f" — {qty}" if qty else " — quantity to follow; please quote a unit price"
    _split(it)
    note = ""
    attic = _fmt_qty(it.attic_qty, it.unit)
    attic_why = it.attic_note or "furnished to the owner per the maintenance material submittal"
    if breakdown and qty and it.net_qty is not None:
        # net, waste, rounding and attic stock each on a line of its own (review 2026-12-03: "net, no waste added" and a
        # closing "No attic stock" sentence were prose a rep had to untangle; the company's RFQ quantity preference)
        if it.qty_note:
            amount += f"  ({it.qty_note})"
        w = float(it.waste_pct or 0)
        w = w * 100 if 0 < w <= 1 else w   # "at 0.1%" was printed for a 10% fraction
        waste = _fmt_qty(it.waste_qty, it.unit) if it.waste_qty is not None else ""
        note += f"\n    net: {_fmt_qty(it.net_qty, it.unit)}"
        note += (f"\n    waste: {waste}" + (f" ({round(w, 2):g}%)" if it.waste_pct is not None else " (mixed percents)")
                 if waste else "")
        if it.rounding_qty is not None:
            note += (f"\n    rounding: +{_fmt_qty(it.rounding_qty, it.unit)} to whole purchase units" if it.rounding_qty
                     else f"\n    rounding: 0 {it.unit}".rstrip())
        note += (f"\n    attic stock: {attic} on top of the order quantity ({attic_why})" if attic
                 else f"\n    attic stock: 0 {it.unit} (none called for in the documents reviewed)".replace("  ", " "))
    else:
        if qty and it.qty_note:
            amount += f"  ({it.qty_note})"
        if attic:
            amount += f"  + {attic} attic stock"
            note += f"\n    attic stock: {attic_why}"
    if it.specified:
        note += f"\n    specified: {'; '.join(it.specified)}"
    return f"- {body}{spec}{amount}{of}{note}".rstrip()


def _carry_over(model: WorksheetModel) -> tuple[dict, dict, dict, dict, dict]:
    """The estimator's edits from the last build — they outlive a Rebuild on purpose."""
    prev = getattr(model, "vendor_rfq", None)
    return (
        dict(getattr(prev, "assignments", None) or {}),
        dict(getattr(prev, "body_overrides", None) or {}),
        dict(getattr(prev, "subject_overrides", None) or {}),
        dict(getattr(prev, "email_overrides", None) or {}),
        dict(getattr(prev, "name_overrides", None) or {}),
    )


def build_rfq(model: WorksheetModel) -> WorksheetModel:
    assignments, body_overrides, subject_overrides, email_overrides, name_overrides = _carry_over(model)

    # Install-only bid (model.labor_only): the owner furnishes ALL material, so no
    # material quote requests go out — the same flag that empties pricing's material
    # roll-up. An RFQ here would ask reps to quote product the company isn't buying.
    if bool(getattr(model, "labor_only", False)):
        model.vendor_rfq = VendorRFQ(enabled=True, line_items=[], drafts=[], omitted=[],
                                     assignments=assignments, body_overrides=body_overrides,
                                     subject_overrides=subject_overrides, email_overrides=email_overrides,
                                     name_overrides=name_overrides)
        return model

    reps, default_rep, sundries = load_vendors()
    header = _header(model)
    import settings as _settings
    prefs = _settings.get_settings()
    breakdown = prefs.get("rfq_quantity_breakdown", "on") == "on"
    suppliers = _library_suppliers()
    # the trade each scope is bid under, so a condition's main material that names no product goes to that trade's
    # supplier instead of the flooring rep or the sundries list (retest 2026-11-21: gypsum board and wall paint were
    # mailed to the sundries vendor as "consumables")
    trade_by_scope = {si.id: (getattr(si, "trade", "") or "") for si in (getattr(model, "scope_items", []) or [])}
    carpet_sy = prefs.get("rfq_carpet_unit", "SY") == "SY"
    from project_scope import FLOORING_LABEL, trade_label, trades_in_words
    # name the trades this estimate actually carries (trade round 2026-11-21: a roofing-only job's RFQ read "Division 9
    # flooring, Drywall & framing, Paint, Electrical, Roofing" because the project has no packages and fell back to the
    # company's trades); the project/company label only when the scopes name none
    scoped = [t for t in dict.fromkeys(trade_by_scope.values()) if t and t != "general"]
    trade = (FLOORING_LABEL if scoped and all(t == "flooring" for t in scoped) else trades_in_words(scoped)) if scoped \
        else trade_label(model.project_id)
    flooring = trade == FLOORING_LABEL
    subject = f"RFQ — {_project_name(model)} — {'Division 9 Flooring' if flooring else trade}"

    fs_by_tag, prod_by_tag = identity.index_by_tag(getattr(model, "finish_schedule", []), model.products)
    install, attic, live_scopes = _index_lines(model)
    # A scope item the estimator EXCLUDED is not in this bid — its product must not be
    # quoted. (Ghost tags imported from a shared spec book, wood base thrown to the
    # carpenter, an alternate that lost.) Withheld, not silently dropped.
    excluded_tags = {identity.ntag(si.finish_tag) for si in (getattr(model, "scope_items", []) or [])
                     if getattr(si, "excluded", False) and si.finish_tag}
    live_tags = {identity.ntag(si.finish_tag) for si in (getattr(model, "scope_items", []) or [])
                 if not getattr(si, "excluded", False) and si.finish_tag}
    excluded_tags -= live_tags   # a tag carried by both an excluded and a live scope is live

    # One tag is one product. A shared spec book mints it twice — the schedule's real row
    # (manufacturer, colour, size) and a bare placeholder ("SPT-1 tile") the spec section
    # left behind — and both used to go out, the same tile quoted to two vendors at two
    # different quantities. Keep the row that actually identifies a product; the rest are
    # reported as duplicates, not emailed.
    best_by_tag: dict[str, object] = {}
    def _rank(p) -> tuple:
        return (bool((p.manufacturer or "").strip()), bool(p.standard_refs),
                bool((p.role or "").strip()), len((p.name or "").strip()))
    for p in model.products:
        nt = identity.ntag(p.finish_tag)
        if not nt:
            continue
        if nt not in best_by_tag or _rank(p) > _rank(best_by_tag[nt]):
            best_by_tag[nt] = p

    derived = _derived_tags(model.products, install)
    omitted: list[dict] = []
    claimed_ids: set = set()
    sundry_items: list[VendorLineItem] = []
    finish_groups: dict[str, dict] = {}          # manufacturer key -> {vendor, manufacturer, items}
    by_mfr_tagged: dict[str, list[VendorLineItem]] = {}   # for folding spec-book duplicates

    def _omit(material: str, manufacturer: str, tag: str, reason: str, **extra) -> None:
        omitted.append({"material": material, "manufacturer": manufacturer,
                        "finish_tag": tag, "reason": reason, **extra})

    for p in model.products:
        sku = identity.finish_identity(p.finish_tag, p, fs_by_tag, prod_by_tag)
        label = (p.name or "").strip() or sku or (p.manufacturer or "").strip()
        ntag = identity.ntag(p.finish_tag)
        # Claim this product's build-up lines BEFORE deciding whether to quote it. A
        # withheld product still owns its rows — otherwise the sweep below picks them up
        # as orphans and the product we deliberately kept off the RFQ reappears on the
        # sundries email under its SKU.
        owned = _match(p, sku, install, derived.get(ntag, frozenset()))
        claimed_ids |= {r["id"] for r in owned}

        if ntag and ntag in excluded_tags:
            _omit(label, p.manufacturer, p.finish_tag, "scope item is excluded from this bid")
            continue
        if ntag and best_by_tag.get(ntag) is not p:
            _omit(label, p.manufacturer, p.finish_tag,
                  f"duplicate entry for {p.finish_tag} — the identified product carries this scope")
            continue
        bare_sku = _norm(sku) in ("", _norm(p.manufacturer), _norm(p.finish_tag))
        if not (p.name or "").strip() and bare_sku:
            # A schedule row that parsed to a manufacturer and nothing else. There is no
            # product here to quote — say so rather than emailing a rep a bare brand name.
            _omit(label or "(blank)", p.manufacturer, p.finish_tag,
                  "no product named — schedule/spec row parsed with no product")
            continue

        matched = owned
        qty, unit, qty_note = _sum(matched)
        aqty, aunit, anote = _attic_for(matched, _names(p, sku), attic)

        net, wpct = _net(matched, unit)
        item = VendorLineItem(
            material=p.name, manufacturer=p.manufacturer, role=p.role, finish_tag=p.finish_tag,
            sku=sku, spec_refs=p.standard_refs, owner_furnished=p.owner_furnished,
            qty=qty, unit=unit or aunit, qty_note=qty_note,
            attic_qty=aqty, attic_note=anote, net_qty=net, waste_pct=wpct,
            key=_line_key("p", ntag, (p.role or "").lower(), sku or _norm(p.name)),
        )
        if carpet_sy and _is_carpet(item, {r["ftype"] for r in matched}):
            _to_sy(item)
        # Routing order matters. A manufacturer with its OWN named rep goes to that rep
        # even when the product is a setting material — a spec'd mortar from a line the
        # tile rep carries is a real quote from that rep. Only then does the generic
        # sundry rule send it to the sundries vendor.
        named = _rep_for(p.manufacturer, reps, None)
        if named is None and _is_sundry(p.role, p.name):
            item.vendor_key = "sundries"
            sundry_items.append(item)
        else:
            v = named or default_rep
            gkey = _group_key(p.manufacturer, named)
            item.vendor_key = gkey
            g = finish_groups.setdefault(gkey, {"vendor": v, "manufacturers": [], "items": []})
            if (p.manufacturer or "Unassigned") not in g["manufacturers"]:
                g["manufacturers"].append(p.manufacturer or "Unassigned")
            g["items"].append(item)
            if p.finish_tag:
                by_mfr_tagged.setdefault((gkey, _norm(p.manufacturer)), []).append(item)

    # A shared spec book mints the SAME finish three ways — the schedule's tagged SKU, a
    # spec-section generic ("Vinyl Composition Floor Tile"), and a basis-of-design line.
    # A rep reading four lines for one product quotes the wrong one. Fold the untagged
    # siblings onto their manufacturer's tagged product as `specified:` when that
    # manufacturer has exactly one — the same rule the sundries already follow, and it
    # folds NOTHING when the manufacturer carries two tagged finishes, because guessing
    # which one the spec section answers for is how a wrong product gets quoted.
    for gkey, g in finish_groups.items():
        kept = []
        for it in g["items"]:
            # …and only onto a host from the SAME manufacturer. One vendor's draft can
            # hold several manufacturers (a tile line AND a setting-material line), and
            # folding across them files a spec'd mortar under a porcelain tile.
            hosts = by_mfr_tagged.get((gkey, _norm(it.manufacturer))) or []
            if it.finish_tag or it.qty is not None or len(hosts) != 1 or hosts[0] is it:
                kept.append(it)
                continue
            host = hosts[0]
            host.specified.append(it.sku or f"{it.manufacturer} {it.material}".strip())
            host.spec_refs = host.spec_refs or it.spec_refs
        g["items"] = kept

    # A spec-section generic with no manufacturer, no tag and no quantity is not a product
    # anybody can quote — it's the specification restated. Withheld with its reason.
    for gkey in list(finish_groups):
        g = finish_groups[gkey]
        kept = []
        for it in g["items"]:
            if not it.finish_tag and not it.manufacturer and it.qty is None:
                _omit(it.material, it.manufacturer, it.finish_tag,
                      "spec-section generic — no manufacturer, no tag, no takeoff quantity")
                continue
            kept.append(it)
        g["items"] = kept
        if not kept:
            del finish_groups[gkey]

    # Everything the build-up buys that no product spoke for — the sundries vendor's
    # actual buy list (mortar, grout, prep, joint filler) plus orphan trim like a tile
    # base's metal edge cap, which has no product row of its own and used to fall through
    # every group and reach nobody. Only rows hanging off a scope that has been taken
    # off: a quantity-less row on an unmeasured scope is a hole the Estimate tab already
    # flags, not something to ask a vendor to price.
    for r in install:
        if r["id"] in claimed_ids or r["scope"] not in live_scopes:
            continue
        if r["ntag"] and r["ntag"] in excluded_tags:
            continue
        it = VendorLineItem(
            material=r["item"], role=r["role"], finish_tag="", from_buildup=True,
            qty=None if r["needs_qty"] else r["qty"], unit=r["unit"],
            qty_note="" if r["needs_qty"] else r["qty_note"],
            # keyed on the row itself, NOT on the finish tag: one job buys ONE grout, and
            # five scopes calling for it is one order line of five scopes' worth. Keying
            # on the tag left five identical grout lines on the sundries email and
            # blocked the spec'd-product fold, which only fires on a single host.
            key=_line_key("b", r["role"], r["own_label"]),
        )
        aqty, aunit, anote = _attic_for([r], set(), attic)
        it.attic_qty, it.attic_note = aqty, anote
        it.unit = it.unit or aunit
        if it.qty is not None:
            # net and waste on their own line, like a product line (the company's RFQ quantity preference), and carpet in
            # square yards (ISSUE-04: "Carpet tile — 290.91 sf", waste folded in)
            it.net_qty, it.waste_pct = _net([r], it.unit)
        if carpet_sy and _is_carpet(it, {r["ftype"]}):
            _to_sy(it)
        mkey = next((k for k in reps if k.lower() in r["item"].lower()), "")
        looks_finish = any(fn in r["item"].lower() for fn in _FINISH_NOUNS)
        supplier = suppliers.get(_norm(r["item"])) or suppliers.get(_norm(r["own_label"]))
        if supplier and not mkey:
            gkey = "lib:" + _norm(supplier)
            it.vendor_key = gkey
            finish_groups.setdefault(gkey, {"vendor": _supplier_vendor(supplier), "manufacturers": [], "items": []})["items"].append(it)
        elif mkey:
            gkey = _group_key(mkey, reps[mkey])
            it.vendor_key = gkey
            g = finish_groups.setdefault(gkey, {"vendor": reps[mkey], "manufacturers": [], "items": []})
            if mkey.title() not in g["manufacturers"]:
                g["manufacturers"].append(mkey.title())
            g["items"].append(it)
        elif ((looks_finish or r["role"] in _PRIMARY_ROLES) and not (r["sundry"] or _is_sundry(r["role"], r["item"]))
              and trade_by_scope.get(r["scope"], "") not in ("", "flooring", "general")):
            # a condition's own main material for another trade (drywall, paint …): that trade's supplier, to assign
            trade = trade_by_scope[r["scope"]]
            from project_scope import trades_in_words
            gkey = f"trade:{trade}"
            it.vendor_key = gkey
            finish_groups.setdefault(gkey, {"vendor": {"name": f"{trades_in_words([trade])} supplier (assign)", "email": ""},
                                            "manufacturers": [], "items": []})["items"].append(it)
        elif (looks_finish or r["role"] in _PRIMARY_ROLES) and not (r["sundry"] or _is_sundry(r["role"], r["item"])):
            # reads like a finish and names nobody — a bullnose, a tile base with no
            # product row. Surfaced under "assign" so the estimator routes it; mailing it
            # to the sundries vendor would ask them to quote tile they don't sell.
            it.vendor_key = "mfr:unassigned"
            finish_groups.setdefault("mfr:unassigned", {"vendor": default_rep, "manufacturers": [], "items": []})["items"].append(it)
        else:
            it.vendor_key = "sundries"
            sundry_items.append(it)

    # Same-line bunching: two scopes buying the same build-up row are one order.
    merged: dict[str, VendorLineItem] = {}
    for it in sundry_items:
        prev = merged.get(it.key)
        if prev is None:
            merged[it.key] = it
        elif it.qty is not None and prev.unit == it.unit:
            prev.qty = (prev.qty or 0) + it.qty
            prev.qty_note = ""
        elif prev.qty is None:
            prev.qty, prev.unit, prev.qty_note = it.qty, it.unit, it.qty_note
    sundry_items = _fold_specified(list(merged.values()))

    # ---- the estimator's edits, applied on top of the derived routing ----
    groups: dict[str, dict] = {
        "sundries": {"vendor": sundries, "manufacturer": "", "items": sundry_items, "kind": "sundries"},
    }
    for gkey, g in finish_groups.items():
        groups[gkey] = {**g, "kind": "finish"}
    if assignments:
        pool = [(vk, it) for vk, g in groups.items() for it in g["items"]]
        for g in groups.values():
            g["items"] = []
        for vk, it in pool:
            target = assignments.get(it.key, vk)
            if target == "__drop__":
                _omit(it.sku or it.material, it.manufacturer, it.finish_tag, "dropped by the estimator",
                      key=it.key, restore_vendor=vk)
                continue
            if target not in groups:
                target = vk
            it.vendor_key = target
            groups[target]["items"].append(it)

    line_items: list[VendorLineItem] = []
    drafts: list[dict] = []
    for vk, g in groups.items():
        items = g["items"]
        if not items:
            continue
        line_items.extend(items)
        kind = g["kind"]
        # An unmapped manufacturer used to render as the bare fallback name, so a project
        # with two of them showed two drafts both called "Finish manufacturer rep
        # (assign)" — indistinguishable in a list you are about to send from.
        base_name = g["vendor"].get("name", "")
        mfrs = " / ".join(m for m in g.get("manufacturers", []) if m and m != "Unassigned")
        if kind == "finish" and g["vendor"] is default_rep and mfrs:
            base_name = f"{mfrs} — rep to assign"
        # the estimator's name for this vendor greets the email — an override that only
        # fixed the address still opened "Hello Finish manufacturer rep (assign),"
        v = {**g["vendor"], "name": name_overrides.get(vk, base_name)}
        rendered = "\n".join(_line(it, breakdown) for it in items)
        if kind == "sundries":
            body = (
                f"Hello {v.get('name', '')},\n\n{header}\n\n"
                f"Please provide pricing for the following consumables{' / setting materials' if flooring else ''} "
                f"(and any distributor-stocked products we source through you):\n\n{rendered}"
            )
            body += (
                "\n\nQuantities shown are our takeoff order quantities. The few lines without one "
                "aren't on the takeoff — a unit price is all we need on those. "
                + ("Where setting materials / adhesives for the specified finishes are not called out in the documents, "
                   if flooring else "Where accessories or installation materials are not called out in the documents, ")
                + "please advise the appropriate products — none assumed.\n\nThank you,\n" + _tt.COMPANY
            )
        else:
            body = (
                f"Hello {v.get('name', '')},\n\n{header}\n\n"
                f"Please provide pricing for the following {mfrs or ('flooring' if flooring else 'specified')} materials:\n\n{rendered}"
                "\n\nQuantities shown are our takeoff order quantities. The few lines without one "
                "aren't on the takeoff — a unit price is all we need on those. Please also advise the "
                + ("recommended adhesives / primers / setting materials" if flooring
                   else "recommended accessories and installation materials")
                + " for these products — none assumed on our end — and note any substitutions requiring "
                "architect approval."
                # attic stock said out loud either way (retest 2026-11-21): silence read as forgotten
                # (each measured line says it on its own when quantities are broken down)
                + ("" if any(getattr(it, "attic_qty", None) or (breakdown and it.qty is not None and it.net_qty is not None)
                             for it in items) else
                   " No attic stock is called for in the documents we reviewed; tell us if the project needs it.")
                + "\n\nThank you,\n" + _tt.COMPANY
            )
        drafts.append({
            "vendor_key": vk,
            "vendor_name": v.get("name", ""),
            "generated_name": base_name,
            "vendor_email": email_overrides.get(vk, v.get("email", "")),
            # The account rep and everyone else at this vendor (vendors.yaml `contacts`).
            # When the estimator sends TO a spec rep, Compose CCs the account rep so the
            # rep who books the order sees the request.
            "account_email": v.get("email", ""),
            "vendor_contacts": [c for c in (v.get("contacts") or [])
                                if isinstance(c, dict) and c.get("email")],
            "subject": subject_overrides.get(vk, subject),
            "body": body_overrides.get(vk, body),
            "generated_body": body,
            "edited": vk in body_overrides,
            "item_count": len(items),
            "kind": kind,
        })
    # Sundries first (the longest list, and the one that always goes out), then the
    # named reps, and the "assign" bucket LAST — it is the needs-attention pile, not the
    # headline, and it used to sort to the top on the strength of the letter F.
    drafts.sort(key=lambda d: (d["kind"] != "sundries", d["vendor_key"] == "mfr:unassigned",
                               d["vendor_name"].lower()))

    model.vendor_rfq = VendorRFQ(
        enabled=True, line_items=line_items, drafts=drafts, omitted=omitted,
        assignments=assignments, body_overrides=body_overrides,
        subject_overrides=subject_overrides, email_overrides=email_overrides,
        name_overrides=name_overrides,
    )
    return model
