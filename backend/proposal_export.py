"""Render a project into the client-facing Bid Proposal.

This is the document the GC's estimator actually reads. It is rendered through the
company's proposal template (company_library.py / library_render.py): ``build_context``
assembles everything the proposal can print, ``template_fields`` turns that into merge
fields — scalars the renderer escapes, and blocks (tables, lists, the signature lines)
built here from escaped data — and the template decides the order and the words around
them. The built-in template prints the full form: who it is to and from, project
information, cost breakdown, alternates, inclusions/exclusions, warranty, then the
itemized materials + quantities per condition and the signature block.

Money discipline: every dollar printed is BID-level (sell). ``pricing.price_model``
returns line ``extended`` at COST — printing those next to a marked-up section total
would hand the reader the margin — so each line prints its own selling price (``sell``:
its cost marked up and rounded once, markup.rollup), and each section is the sum of its
printed lines. Nothing is scaled or nudged; a bid saved before per-line pricing is
scaled and reconciled as it was when it was sent (per_line, _scaled, _reconcile).

Rendering is self-contained HTML → PDF via pdf_render (WeasyPrint, then Chrome). ``?format=html`` is
the no-Chrome fallback and the layout-iteration loop.
"""
from __future__ import annotations

import html as _html
import logging
import re
from datetime import date, timedelta
from pathlib import Path

from trade_labels import display_name
import tenant_text as _tt

log = logging.getLogger(__name__)

# Extraction annotations that are honest INTERNALLY but read as unfinished work on a
# client document — "LVT - product not scheduled ('…' but no spec found)" tells the
# estimator the truth and tells the GC we didn't finish. The allowance language and the
# General Notes carry that truth on the proposal; the item name gets cleaned.
_ANNOT = re.compile(r"\s*[-–—]\s*(?:product not scheduled|sealer product not named).*$", re.I)
_PAREN = re.compile(r"\s*\((?:[^()]*(?:not scheduled|no spec|implied by|not named)[^()]*)\)|\s*\(check\)", re.I)


def _client_item(item) -> str:
    text = re.sub(r"\s+— not named in reviewed condition evidence$", " — product to be selected", str(item or ""))
    s = _PAREN.sub("", _ANNOT.sub("", text))
    return re.sub(r"\s+", " ", s).strip(" -–—") or str(item or "")


# a review note the takeoff writes for the estimator ("Adhesive — not named in reviewed condition evidence"): never
# client words (live test R8: a proposal's Inclusions printed it)
_REVIEW_NOTE = re.compile(r"\s*[-–—]+\s*not named in reviewed condition evidence\s*$", re.I)


def client_words(text) -> str:
    """`text` with every evidence/review note removed (the note, a "(not scheduled …)" aside, "- product not scheduled")."""
    s = _PAREN.sub("", _ANNOT.sub("", _REVIEW_NOTE.sub("", str(text or ""))))
    return re.sub(r"\s+", " ", s).strip(" -–—")


# a condition's main item is its finish or material line, never a supporting row (its adhesive, primer, trim, labor)
MAIN_ROLES = ("finish", "base", "material")
SUPPORT_ROLES = frozenset({"adhesive", "primer", "trim", "sundry", "labor", "prep", "protection", "membrane", "sealant",
                           "weld_rod", "self_leveler", "moisture_barrier", "transition", "grout", "mortar", "sealer",
                           "underlayment", "cushion", "freight", "equipment", "attic_stock"})


def line_name(line) -> str:
    """A priced line's name as the client reads it everywhere: its "Description on the proposal" when one is set, else
    its item — the name the app's estimate shows (EstimateWorkbench lineName). The proposal's sections, the bid sheet and
    the CSV/XLSX read it here, so an add-on or a line never has two names in one bid (live check of c95e4050c)."""
    return str((line or {}).get("description") or (line or {}).get("item") or "")


def wordy(tag) -> bool:
    """A condition named in words ("Flex duct", "Supply duct 8"Ø": the HVAC model's, or a person's), not a code ("GWB",
    "LVT-1"): its item may read the same, and it is no code to keep out of the client's words."""
    return bool(re.search(r"[a-z]{2}", str(tag or "")))


def main_item(lines, tag="", tags=frozenset()) -> str:
    """The client name of the condition whose estimate lines are `lines`: its finish line, else a base/material line, else
    any line that is no supporting row, with review notes removed; never a code or the condition's tag ("" when none)."""
    rows = [ln for ln in lines or [] if (ln.get("item") if isinstance(ln, dict) else getattr(ln, "item", ""))]
    role = lambda ln: str((ln.get("role") if isinstance(ln, dict) else getattr(ln, "role", "")) or "")
    order = [ln for r in MAIN_ROLES for ln in rows if role(ln) == r] + [
        ln for ln in rows if role(ln) not in MAIN_ROLES and role(ln) not in SUPPORT_ROLES]
    for ln in order:
        # the line's "Description on the proposal" (an estimate line's override, pricing's `description`) names it first:
        # it is where a condition nothing else names is given its item (the unnamed_scope block's one click)
        own = ln.get("description") if isinstance(ln, dict) else ""
        name = client_words(own) or client_words(ln.get("item") if isinstance(ln, dict) else getattr(ln, "item", ""))
        if name and not _is_code(name, tags) and (tag_key(name) != tag_key(tag) or (wordy(tag) and not coded_label(tag, tags))):
            return name
    return ""


def coded_label(tag, tags=frozenset()) -> bool:
    """A tag that is a code with a duplicate's or a floor's label after it ("A-1 — Verify6 Twin", "G-1 — 2nd Floor"):
    lower-case letters, but no words of an item (live check of c95e4050c: a line named by such a tag printed as a scope
    bullet). frontend lib/proposalScope.js codedLabel."""
    t = " ".join(str(tag or "").split())
    from modules.estimator_guide.extract_merge import level_base_tag
    base = re.split(r"\s+[—–]\s+|\s+-\s+", t, maxsplit=1)[0].strip()
    if base == t:
        base = level_base_tag(t)
    return bool(base) and base != t and _is_code(base, tags)

_MEASURE_LABELS = (           # readiness._MEASURE_FIELDS, with print labels
    ("area_sf", "SF"), ("perimeter_lf", "LF perimeter"), ("wall_sf", "SF wall"),
    ("volume_cy", "CY"), ("count", "EA"), ("joint_lf", "LF joint"), ("seam_lf", "LF seam"), ("steps", "steps"),
)

# Where each open item is fixed, in the app's own tabs (the readiness panel turns these into links; an agent reads
# them as the place to send a person). `tab` is a project tab key; `route` a page outside the project.
FIX = {
    "estimate": {"tab": "estimate", "label": "Open the estimate"},
    "review": {"tab": "estimate", "anchor": "estimate-review", "label": "Open the estimate review"},
    "canvas": {"route": "canvas", "label": "Review on the takeoff"},
    "scope": {"tab": "scope", "label": "Open the scope"},
    "bid": {"tab": "bid", "anchor": "bid-build", "label": "Fill it in on the proposal"},
    "audit": {"tab": "audit", "label": "Open the bid record"},
    "rfis": {"tab": "rfis", "label": "Open the RFIs"},
    "docs": {"tab": "docs", "label": "Open the documents"},
    "library": {"route": "library", "label": "Open the Library"},
    "overlaps": {"route": "canvas", "anchor": "overlaps", "label": "Review the possible double counts"},
    "qa": {"tab": "home", "anchor": "qa", "label": "Open the QA review queue"},
}
CLARIFICATION = "Clarification: "   # BidTab.jsx CLAR: an answered question kept on the exclusions list
_CLARIFY_WORDS = ("exclu", "by others", "qualified", "allowance", "not included", "leave out", "omit")


def _answered_clarifications(model, already) -> list[str]:
    """An answered question whose chosen option excludes, qualifies or allows for something prints as a clarification
    (trade round 2026-11-21, roof: "Exclude underlayment and starter … carry them as a $0 qualified exclusion" was
    answered, but the proposal's exclusions never said so). Kept once; a hand-kept clarification is never doubled."""
    have = " ".join(str(x).lower() for x in already or [])
    out = []
    for q in getattr(model, "questions", []) or []:
        if getattr(q, "status", "") != "decided" or not getattr(q, "choice", ""):
            continue
        opt = next((o for o in getattr(q, "options", []) or [] if getattr(o, "key", "") == q.choice), None)
        label = (getattr(opt, "label", "") or "").strip() if opt else ""
        if not label or not any(w in label.lower() for w in _CLARIFY_WORDS) or label.lower()[:40] in have:
            continue
        out.append(f"{CLARIFICATION}{label}")
    return out
_RESPONSIBILITY = "Responsibility unresolved — excluded from priced total"
_BY_OTHERS = "Work by others — excluded from contractor costs"
_SELECTION = "Selection pending — not in the total"
LEFT_OUT = "by others, not included"   # a line left out of the bid (pricing left_out): its words on the Exclusions list


_NEEDS_SIZE = re.compile(r"\bneeds\s+size\b", re.I)   # hvac_model.condition_name: "Supply duct — Needs size"


def _without_tag(text: str, tag: str) -> str:
    """`text` with the condition's tag taken out where it stands as a word ("GWB Gypsum board" -> "Gypsum board")."""
    if not str(tag or "").strip():
        return text
    out = re.sub(rf"(?<![A-Za-z0-9]){re.escape(str(tag).strip())}(?![A-Za-z0-9])", " ", str(text or ""), flags=re.I)
    return re.sub(r"\s+", " ", out).strip(" -–—:")


def plain_name(item, tag="", fallback="", tags=frozenset()) -> str:
    """An estimate line's item as the client reads it: no review notes, no "(check)", no condition tag ("GWB — by
    others" printed on a client copy: tester 2026-12-15); a line named only by a code takes `fallback` (its condition's
    own name)."""
    name = _without_tag(client_words(item), tag)
    if not name or _is_code(name, tags) or tag_key(name) == tag_key(tag):
        name = _without_tag(client_words(fallback), tag)
        if not name or _is_code(name, tags):
            name = _tag_kind(tag) or _letters_kind(tag) or _SPELLED.get(re.sub(r"\d+[A-Z]?$", "", tag_key(tag)), "")
    return (name[:1].upper() + name[1:]) if name else ""


BY_OTHERS_ONLY = "by others"   # an item's installation left out: its material is in the bid


# words a count never makes plural: a material, not a thing ("Installation of shower glass", never "glasss")
_MASS_NOUNS = frozenset({"glass", "glazing", "hardware", "equipment", "millwork", "casework", "framing", "blocking",
                         "insulation", "flooring", "trim", "base", "carpet", "tile", "drywall", "furniture", "signage"})


def _plural(word: str) -> str:
    """One English noun in the plural: door → doors, box → boxes, brush → brushes, assembly → assemblies; one that is
    already plural, or a material (_MASS_NOUNS), stays."""
    low = word.lower()
    if low in _MASS_NOUNS or (low.endswith("s") and not low.endswith("ss")):
        return word
    if re.search(r"(?:ss|x|z|ch|sh)$", low):
        return word + "es"
    if re.search(r"[^aeiou]y$", low):
        return word[:-1] + "ies"
    return word + "s"


def _size_token(token: str) -> bool:
    """A size or a dimension's separator ("2'-8", "3-0x7-0", "x", "×", "(flush)"): what follows the item's noun."""
    return bool(re.search(r"\d", token)) or token.lower() in ("x", "×", "by") or token[:1] in "(—–-"


def _what(name: str, unit: str = "") -> str:
    """An item's name inside a sentence ("Installation of solid core wood doors"): a count's name in the plural, the first
    word lowered unless it is a code or an acronym (GWB, LVT stay). The plural goes on the item's noun, before its size
    and the words after a comma, never on the last word ("solid core wood door 2'-8 x 6'-8 flushs": retest 2026-12-16,
    item 6): "Solid core wood doors 2'-8 x 6'-8 flush", "Doors, flush"."""
    words = str(name or "").split()
    if not words:
        return ""
    if str(unit or "").lower() in ("ea", "each"):
        end = next((i for i, w in enumerate(words) if i and _size_token(w)), len(words))
        end = min(end, next((i + 1 for i, w in enumerate(words[:end]) if w.endswith(",")), end))
        head = next((i for i in range(end - 1, -1, -1) if re.fullmatch(r"[A-Za-z]{2,},?", words[i])), None)
        if head is not None and not (words[head].rstrip(",").isupper() and len(words[head]) > 1):
            comma = "," if words[head].endswith(",") else ""
            words[head] = _plural(words[head].rstrip(",")) + comma
    if not (words[0].isupper() or any(ch.isdigit() for ch in words[0])):
        words[0] = words[0][:1].lower() + words[0][1:]
    return " ".join(words)


_INSTALL_WORDS = re.compile(r"\s*\b(install(?:ation|ed)?|labor|labour)\b\s*$", re.I)


def _material_in_bid(lines) -> dict:
    """{scope item id: its lines still priced in the bid that are not labor}."""
    out: dict = {}
    for l in lines or []:
        if (l.get("scope_item_ref") and not l.get("left_out") and not l.get("by_others") and l.get("extended") is not None
                and l.get("role") != "labor"):
            out.setdefault(l["scope_item_ref"], []).append(l)
    return out


def split_names(lines, names=None, tags=frozenset()) -> set[str]:
    """The plain names (lower case) of items left out as work by others on one condition while still priced in the bid on
    another ("Carpet tile" by others at CPT-2, priced at CPT-1). The client copy names the scope of each side for these,
    never a blanket exclusion of an item it charges for (Michael, 2026-12-18)."""
    carried, out = set(), set()
    for l in lines or []:
        name = plain_name(l.get("item"), str(l.get("finish_tag") or "").strip(),
                          (names or {}).get(l.get("scope_item_ref"), ""), tags).lower()
        if not name:
            continue
        if l.get("left_out"):
            out.add(name)
        elif not l.get("by_others") and l.get("extended") is not None:
            carried.add(name)
    return out & carried


def left_out_exclusions(lines, names=None, tags=frozenset(), where=None) -> list[str]:
    """The Exclusions lines for the estimate lines left out of the bid as work by others (the readiness gate's one
    click, estimating_edits lines_by_others), one per item left out whole, by its plain name, never its tag ("Ceramic
    tile — by others, not included": tester 2026-12-15, item 3). `lines` may hold every priced line: a labor line left
    out while its condition's material is still in the bid is its installation only ("Installation of solid core wood
    doors — by others"; live test 2026-12-15, item 20). `names`: {scope item id: the condition's own name} for a line
    named only by a code. `where`: {scope item id: its areas, else its tag}, named after an item the bid still prices on
    another condition ("Carpet tile at Bedroom 2 — by others, not included")."""
    material_in = _material_in_bid(lines)
    split = split_names(lines, names, tags)
    out = []
    for l in lines or []:
        if not l.get("left_out"):
            continue
        tag = str(l.get("finish_tag") or "").strip()
        own = (names or {}).get(l.get("scope_item_ref"), "")
        material = material_in.get(l.get("scope_item_ref")) or []
        if l.get("role") == "labor" and material:
            main = next((x for x in material if x.get("role") in MAIN_ROLES), material[0])
            name = plain_name(main.get("item"), tag, own, tags) or _INSTALL_WORDS.sub("", plain_name(l.get("item"), tag, own, tags))
            text = f"Installation of {_what(name, main.get('unit') or l.get('unit'))} — {BY_OTHERS_ONLY}" if name else ""
        else:
            name = plain_name(l.get("item"), tag, own, tags)
            at = (where or {}).get(l.get("scope_item_ref"), "") if name.lower() in split else ""
            text = f"{name}{f' at {at}' if at else ''} — {LEFT_OUT}" if name else ""
        if text and text not in out:
            out.append(text)
    return out


def _tag_and_name(line, names=None, tags=frozenset(), sep=" ") -> str:
    """A line as the readiness check names it to the estimator: its tag, then its item where the item says more than the
    tag ("DR-B 5-0x6-8 DR-B 5-0x6-8" repeated a line named only by its tag: retest 2026-12-16, item 7)."""
    tag = str(line.get("finish_tag") or "").strip()
    raw = _client_item(line.get("item"))
    name = raw if wordy(tag) or not tag else plain_name(raw, tag, (names or {}).get(line.get("scope_item_ref"), ""), tags)
    if not tag:
        return f"Estimate{sep}{name}".strip() if sep.strip() else name
    return f"{tag}{sep}{name}" if name and tag_key(name) != tag_key(tag) else tag


def _g_pct(v) -> str:
    """3.0 -> "3", 2.5 -> "2.5" — a percentage reads whole when it is."""
    f = float(v)
    return str(int(f)) if abs(f - round(f)) < 1e-9 else f"{f:g}"


def _e(s) -> str:
    return _html.escape(str(s if s is not None else ""))


def _money(v, currency="USD") -> str:
    from display_format import money
    return money(v, currency)


# Units counted in whole things: a whole count prints without decimals ("4 EA", "1 LS"), never "4.00 EA" (e2e round 4)
_COUNT_UNITS = {"EA", "EACH", "LS", "PR", "PAIR", "SET", "SETS", "LOT", "CT", "COUNT", "PC", "PCS", "STEPS", "OPENINGS"}


def _whole_count(v, unit) -> bool:
    return str(unit or "").strip().upper() in _COUNT_UNITS and isinstance(v, (int, float)) and float(v).is_integer()


def _qty(v, precise=False, unit="", places=None) -> str:
    """A printed quantity, to the hundredth a line is priced on (markup.line_amount: its printed two-decimal quantity × its
    unit cost): "558.35" beside the amount 558.35 × $2.00 makes, never "558" (W10 e). A whole quantity prints whole unless
    `precise` (another trade's bid, or metric: every quantity to the hundredth). `places`: a typed quantity's own decimals
    (markup.qty_places, owner E2: 558.354 prints 558.354, as it is priced)."""
    if _whole_count(v, unit):
        return f"{v:,.0f}"
    if not isinstance(v, (int, float)):
        return "—"
    if places is not None and places != 2:
        return f"{_half_up(v, places):,.{places}f}"
    # half-up like every other figure on the page: format()'s half-to-even printed 100.5 as "100" and 101.5 as "102"
    q = _half_up(v, 2)
    return f"{q:,.2f}" if precise or not float(q).is_integer() else f"{q:,.0f}"


def _pl(n, one: str, many: str | None = None) -> str:
    """'1 line', '3 lines' — never 'line(s)' on a page a person reads."""
    return f"{n} {one if n == 1 else (many or one + 's')}"


def _half_up(value: float, places: int = 2) -> float:
    from decimal import ROUND_HALF_UP, Decimal
    return float(Decimal(repr(float(value))).quantize(Decimal(1).scaleb(-places), rounding=ROUND_HALF_UP))


def _unit_money(unit: float, places: int, currency="USD") -> str:
    """A unit price with up to `places` decimals (at least two): $2.70, $0.0712. A client document prints a unit price
    of a dollar or more to the cent and one below a dollar to four places (_unit_text); it never prints the six-decimal
    price that once made quantity × price reconcile (e2e round 2: $1.571427/sf)."""
    if places <= 2:
        return _money(unit, currency)
    from display_format import MINUS, currency_symbol
    whole, frac = f"{abs(unit):,.{places}f}".split(".")
    frac = frac.rstrip("0").ljust(2, "0")
    return (MINUS if unit < 0 else "") + f"{currency_symbol(currency)}{whole}.{frac}"


_MONTHS = ("Jan", "Feb", "Mar", "Apr", "May", "Jun", "Jul", "Aug", "Sep", "Oct", "Nov", "Dec")


def date_text(value) -> str:
    """One date format on the proposal: "Nov 14, 2026". ISO dates, US m/d/y dates and datetimes all print the same way
    (e2e 2026-10-31: "2026-10-31" beside "05/16/2025"). Text that is not a date prints as typed."""
    s = str(value or "").strip()
    m = re.match(r"^(\d{4})-(\d{1,2})-(\d{1,2})(?:[T ].*)?$", s)
    if m:
        y, mo, d = int(m.group(1)), int(m.group(2)), int(m.group(3))
    else:
        m = re.match(r"^(\d{1,2})[/.-](\d{1,2})[/.-](\d{4}|\d{2})$", s)
        if not m:
            return s
        mo, d, y = int(m.group(1)), int(m.group(2)), int(m.group(3))
        y += 2000 if y < 100 else 0
    if not (1 <= mo <= 12 and 1 <= d <= 31):
        return s
    return f"{_MONTHS[mo - 1]} {d}, {y}"


def _scaled(lines: list[dict], cost_total: float, bid_total: float) -> list[dict]:
    """Cost-level lines → sell-level lines that sum EXACTLY to their share of bid_total.
    Ratio-scale unit price + extended, then put the cent ROUNDING drift on the largest
    line — a GC estimator WILL add the column, and being $3 off reads as sloppy.

    The target is the given lines' own sell share. When some priced lines are not
    printed (untagged scope), their cost is NOT moved onto a printed line; the caller
    discloses it separately. Only drift that per-line cent rounding can produce is
    corrected; anything larger is left visible rather than hidden in one line."""
    ratio = (bid_total / cost_total) if cost_total else 1.0
    out = []
    for ln in lines:
        ext = ln.get("extended")
        up = ln.get("unit_price")
        out.append({**ln,
                    "extended": round(ext * ratio, 2) if isinstance(ext, (int, float)) else None,
                    "unit_price": round(up * ratio, 2) if isinstance(up, (int, float)) else None})
    priced = [l for l in out if isinstance(l.get("extended"), (int, float))]
    if priced:
        cent_drift = 0.005 * len(priced) + 0.01   # the most per-line cent rounding can move
        cost = sum(l["extended"] for l in lines if isinstance(l.get("extended"), (int, float)))
        target = bid_total if abs(cost - cost_total) <= cent_drift else cost * ratio
        drift = round(target - sum(l["extended"] for l in priced), 2)
        if drift and abs(drift) <= cent_drift * max(1.0, abs(ratio)):
            largest = max(priced, key=lambda l: l["extended"])
            largest["extended"] = round(largest["extended"] + drift, 2)
    return out


def per_line(totals: dict | None) -> bool:
    """Totals the pricing engine figured line by line (markup.rollup): every line carries its own selling price, each
    section is the sum of its lines and each row is a sum of printed figures, so nothing is scaled or nudged here.
    Older totals (a bid saved before 2026-10-31) are scaled and reconciled as they were when they were sent."""
    return isinstance(totals, dict) and totals.get("rounding") == "per_line"


def _at_sell(line: dict) -> dict:
    """A priced line at its selling price (pricing.price_model `sell`)."""
    ext, up, sell = line.get("extended"), line.get("unit_price"), line.get("sell")
    if not isinstance(ext, (int, float)) or not isinstance(sell, (int, float)):
        return dict(line)
    ratio = sell / ext if ext else 1.0
    qty = line.get("qty")
    # the price at full precision, so the quantity times it is the amount (a unit price rounded to the cent here put 3.19 x
    # 1,414.59 = 4,512.54 beside 4,514.16 in a company's own bid sheet); the printers round for display
    price = (sell / qty if isinstance(qty, (int, float)) and qty else up * ratio) if isinstance(up, (int, float)) else None
    return {**line, "extended": sell, "unit_price": price}


def _installed_sell(priced: dict) -> list[dict]:
    """The installed-priced finish lines at sell (pricing.py's installed method): each its cost at the installed margin.
    The rows included in an installed price (its labor, its adhesive) print nothing of their own."""
    totals = priced["totals"]
    rows = [l for l in priced["lines"] if l.get("matched_by") == "installed" and isinstance(l.get("extended"), (int, float))]
    if per_line(totals):
        return [_at_sell(l) for l in rows]
    return _scaled(rows, totals.get("installed_cost") or 0.0, totals.get("installed_bid") or 0.0) if rows else []


def component_sell_lines(priced: dict) -> list[dict]:
    """Project component bids by their own cost category, excluding shared fees."""
    totals, lines = priced['totals'], priced['lines']
    installed = _installed_sell(priced)
    lines = [l for l in lines if not l.get('installed')]
    if per_line(totals):
        return [_at_sell(l) for l in lines] + installed
    if totals.get('pricing_engine') != 'stack':
        projected = _scaled([l for l in lines if l.get('role') == 'labor'], totals['labor_cost'], totals['labor_bid'])
        projected += _scaled([l for l in lines if l.get('role') != 'labor'], totals['material_cost'], totals['hard_material_bid'])
    else:
        from markup import margin_factor
        groups, factors = {}, {}
        for step in totals.get('markup_steps', []):
            if step['kind'] in ('cost', 'margin'):
                factor = 1 + step.get('rate_pct', 0) / 100 if step['kind'] == 'cost' else margin_factor(step['rate_pct'])
                for category in step['categories']:
                    factors[category] = factors.get(category, 1) * factor
        for line in lines:
            category = line.get('cost_category') or ('labor' if line.get('role') == 'labor' else 'material')
            groups.setdefault(category, []).append(line)
        projected = []
        for category, rows in groups.items():
            cost = sum(line.get('extended') or 0 for line in rows)
            target = totals.get('category_bids', {}).get(category, cost)
            if category == 'travel':
                # Generated mileage/lodging has no component row. Its share
                # belongs in the summary, not in an unrelated travel line.
                # Scale the explicit costs directly: a credit can cancel the
                # generated charge, leaving a zero category total but a real
                # credit that still needs to appear on its own line.
                target = round(cost * factors.get(category, 1), 2)
            if cost == 0:
                # Offsetting charges/credits still each carry their margin.
                factor = factors.get(category, 1)
                projected.extend({**line,
                    'extended': round(line['extended'] * factor, 2) if line.get('extended') is not None else None,
                    'unit_price': round(line['unit_price'] * factor, 2) if line.get('unit_price') is not None else None}
                    for line in rows)
            else:
                projected.extend(_scaled(rows, cost, target))
    by_id = {line['id']: line for line in projected}
    return [by_id[line['id']] for line in lines] + installed


def _labels(si):
    """_MEASURE_LABELS for this scope item. Another trade's linear condition (no area) is a run — conduit, pipe, duct,
    fence, a beam line — so it prints "LF", not "LF perimeter" (trade check 2026-10-30). An area keeps its perimeter."""
    m = getattr(si, "measure", None)
    if not getattr(si, "trade", "") or float(getattr(m, "area_sf", 0) or 0) > 0:
        return _MEASURE_LABELS
    return tuple((field, "LF" if field == "perimeter_lf" else label) for field, label in _MEASURE_LABELS)


def _measures(si, units_system="imperial", precise=False) -> str:
    """The condition's measured quantities as the schedule prints them: to the hundredth where the itemized lines print
    to the hundredth (`precise`: another trade's bid, or metric), so a measured 3,675.45 SF reads the same in both."""
    m = getattr(si, "measure", None)
    if m is None:
        return "—"
    parts = []
    for field, label in _labels(si):
        try:
            v = float(getattr(m, field, 0) or 0)
        except (TypeError, ValueError):
            continue
        if v > 0:
            from display_format import quantity
            v, label = quantity(v, label, units_system)
            whole = field in ("count", "steps") and float(v).is_integer()
            # a fraction prints to the hundredth, as the itemized lines print it (_qty): "558.35 SF", never "558 SF" (W10 e)
            q = _half_up(v, 2)
            parts.append(f"{q:,.2f} {label}" if (precise or units_system == "metric" or field == "volume_cy"
                                                 or not float(q).is_integer()) and not whole
                         else f"{q:,.0f} {label}")
    return " · ".join(parts) or "—"


def _primary_measure(si, units_system="imperial"):
    """(value, print label) of the condition's first measured quantity — what "4 EA included at $0" adds up."""
    m = getattr(si, "measure", None)
    for field, label in _labels(si):
        try:
            v = float(getattr(m, field, 0) or 0) if m is not None else 0
        except (TypeError, ValueError):
            continue
        if v > 0:
            from display_format import quantity
            return quantity(v, label, units_system)
    return None


# ── what a condition IS, in the GC's words: tag + manufacturer/product + rooms (proposal parity 2026-11-05) ──────────
# "TL1 / LVT1 / CPT1 / UNASSIGNED FLOOR / RB1 — base" printed where the estimator's own proposals name each finish tag
# with its product and the rooms it goes in. The product comes from the condition's product, else the finish schedule
# row for its tag; the rooms from where it was traced, else its rooms, else the schedule's location.
UNASSIGNED_LABEL = "UNASSIGNED FLOOR"
# a tag's letters → the kind of finish, for a condition whose type and schedule row are both silent
_TAG_KINDS = {"CPT": "carpet", "CT": "ceramic tile", "TL": "tile", "T": "tile", "PT": "porcelain tile", "PTL": "porcelain tile",
              "WT": "wall tile", "QT": "quarry tile", "LVT": "luxury vinyl tile", "LVP": "luxury vinyl plank",
              "VCT": "vinyl composition tile", "SV": "sheet vinyl", "RF": "resilient flooring", "RES": "resilient flooring",
              "RB": "resilient base", "VB": "vinyl base", "TB": "tile base", "WB": "wall base", "TR": "transition",
              "RT": "rubber tile", "RS": "rubber sheet", "WD": "wood flooring", "EP": "epoxy flooring",
              "SC": "sealed concrete"}
# the two flooring types that are abbreviations; the client reads the words (the condition's own item name wins where it has one)
_FLOORING_CODE_WORDS = {"lvt": "luxury vinyl tile", "vct": "vinyl composition tile"}
# a flooring type that is only the item's first word: the client reads the item's whole name ("Ceramic" printed alone as
# a scope bullet: retest 2026-12-16, item 3); frontend lib/proposalScope.js TYPE_WORDS
_FLOORING_TYPE_WORDS = {"ceramic": "ceramic tile", "porcelain": "porcelain tile"}
MAX_ROOMS = 10


# frontend lib/proposalScope.js SPELLED
_SPELLED = {"GWB": "gypsum board", "GYP": "gypsum board"}


def _letters_kind(tag) -> str:
    """What a flooring tag's own letters name, with or without a number ("LVP", "LVP-2": luxury vinyl plank)."""
    m = re.match(r"^([A-Z]+)\d*[A-Z]?$", tag_key(tag))
    return _TAG_KINDS.get(m.group(1), "") if m else ""


# the luxury vinyl tag family: a finish schedule's "LVT" and the legend's "LVP" (LUXURY VINYL PLANK) are one finish
_LV_FAMILY = frozenset({"LV", "LVT", "LVP", "LVF", "LVS", "LVR"})


def _code_parts(tag):
    """(letters, number) of a finish code ("LVT-1" → ("LVT", "1"), "LVP" → ("LVP", "")), or None for anything else."""
    m = re.match(r"^([A-Z]+)(\d*)[A-Z]?$", tag_key(tag))
    return (m.group(1), m.group(2)) if m else None


def same_finish(code, other) -> bool:
    """Do two finish codes plainly name the same finish: the same code, or one tag family (LVT and LVP: luxury vinyl;
    LVT and LVT-1) whose numbers do not differ ("LVT-1" is not "LVP-2"). frontend lib/proposalScope.js sameFinish."""
    a, b = _code_parts(code), _code_parts(other)
    if not a or not b:
        return False
    fam = lambda letters: "LV" if letters in _LV_FAMILY else letters  # noqa: E731
    return fam(a[0]) == fam(b[0]) and (not a[1] or not b[1] or a[1] == b[1])


def legend_words(code, named: dict) -> tuple[str, list[str]]:
    """The words a legend or schedule prints for a finish code: {code key: words} by its own code, else by the one finish
    of its tag family (same_finish: the schedule tags it LVT, the legend prints LUXURY VINYL PLANK under LVP). → (words,
    others): others are the family's words when no one of them is it (the code's kind must not contradict them)."""
    k = tag_key(code)
    if named.get(k):
        return named[k], []
    hits = list(dict.fromkeys(w for key, w in named.items() if w and same_finish(code, key)))
    return (hits[0], []) if len(hits) == 1 else ("", hits)


def contradicts(kind: str, others: list[str]) -> bool:
    """A kind guessed from a code word ("luxury vinyl tile" for LVT) that the drawings' own words for that family do not
    say ("LUXURY VINYL PLANK"): never printed."""
    last = (str(kind or "").split() or [""])[-1].lower()
    return bool(others and last and not any(last in str(o).lower() for o in others))


def _printed_name(text) -> str:
    """A schedule row's words as the client reads them: a legend's own name before them ("Finish legend · …") dropped."""
    t = " ".join(str(text or "").split())
    return client_words(re.sub(r"^[^·]*\b(?:legend|key)\s*·\s*", "", t, flags=re.I))


def _schedule_names(project_id, priced) -> dict:
    """{scope item id: the words its drawing schedule prints}, from the priced lines' ``schedule_text`` (main
    _with_schedule_text, which the priced-estimate endpoint applies; applied here when the lines came without it and the
    app is loaded). Names only, never a dollar: a frozen bid's lines are not changed."""
    lines = list((priced or {}).get("lines") or [])
    if project_id and not any(isinstance(ln, dict) and ln.get("schedule_text") for ln in lines):
        import sys
        app = sys.modules.get("main")
        if app is not None and hasattr(app, "_with_schedule_text"):
            try:
                lines = app._with_schedule_text(project_id, {"lines": lines}).get("lines") or lines
            except Exception:   # noqa: BLE001 - the scope stands without the schedule's words
                log.debug("schedule words for the proposal unavailable", exc_info=True)
    out: dict = {}
    for ln in lines:
        if isinstance(ln, dict) and ln.get("scope_item_ref") and ln["scope_item_ref"] not in out:
            name = _printed_name(ln.get("schedule_text"))
            if name:
                out[ln["scope_item_ref"]] = name
    return out


def tag_key(tag) -> str:
    return re.sub(r"[^A-Z0-9]", "", str(tag or "").upper())


def is_unassigned(tag) -> bool:
    """A takeoff's holding tag for floor no finish was given to (floor_auto.UNASSIGNED): never client scope."""
    return tag_key(tag).startswith("UNASSIGNED")


def _is_code(text, tags=frozenset()) -> bool:
    """A code, not words: "WALL-1", "GWB", "LVT1", or another condition's tag (live test #48: the proposal's scope read
    "GWB WALL-1" from a schedule row whose only words were a wall-type code)."""
    t = " ".join(str(text or "").split())
    return bool(t) and (bool(re.fullmatch(r"[A-Z]{1,6}(?:[- ]?\d+[A-Z]?)?", t)) or tag_key(t) in tags)


def _tag_kind(tag) -> str:
    m = re.match(r"^([A-Z]+)\d", tag_key(tag))
    return _TAG_KINDS.get(m.group(1), "") if m else ""


def _schedule_rows(model) -> dict:
    rows = {}
    for row in getattr(model, "finish_schedule", []) or []:
        key = tag_key(getattr(row, "tag", ""))
        if key and key not in rows:
            rows[key] = row
    return rows


def _schedule_product(row) -> str:
    """The schedule row's manufacturer, product, color and size as printed, else its description."""
    if row is None:
        return ""
    parts: list[str] = []
    for field in ("manufacturer", "product", "color", "size"):
        text = " ".join(str(getattr(row, field, "") or "").split())
        if text and text.lower() not in " ".join(parts).lower():
            parts.append(text)
    return " ".join(parts) or " ".join(str(getattr(row, "description", "") or "").split())


def _rooms_of(si, rooms_by_id: dict) -> list[str]:
    """Where the condition was traced (its measure buckets' rooms), else the rooms it is bound to. Never "Unassigned"."""
    names: list[str] = []
    for bucket in getattr(si, "measure_by", None) or []:
        room = " ".join(str(getattr(bucket, "room", "") or "").split())
        if room and room.lower() != "unassigned" and room not in names:
            names.append(room)
    if not names:
        for rid in getattr(si, "room_ids", None) or []:
            r = rooms_by_id.get(rid)
            label = " ".join(x for x in (str(getattr(r, "name", "") or "").strip(), str(getattr(r, "number", "") or "").strip()) if x) if r else ""
            if label and label not in names:
                names.append(label)
    return names


def areas_text(rooms: list[str], location: str = "") -> str:
    if rooms:
        shown = rooms[:MAX_ROOMS]
        rest = len(rooms) - len(shown)
        return trades_words(shown + ([f"{rest} more"] if rest else []))
    return " ".join(str(location or "").split())


def scope_text(tag: str, product: str, kind: str, areas: str) -> str:
    """"Sampleco Field Grey 12x24 porcelain tile: Lobby, Corridor 102 and Toilet 103" — what it is, where. The client reads
    the work, not the condition's tag (R8: "VF2-WALL Drywall & framing", "WALL-1 drywall"); "" when nothing names the
    work (the tag is never client scope)."""
    what = client_words(product or kind)
    if product and kind and kind.lower() not in product.lower():
        what = client_words(f"{product} {kind}")
    if not what:
        return ""      # nothing names the work: left out (unnamed_scope says why), never its tag (tester 2026-12-15)
    head = what[:1].upper() + what[1:]
    return f"{head}: {areas}" if areas else head


# title_block field → the proposal's project-information key
_PLANS_FIELDS = {"address": "address", "architect": "architect", "building_owner": "owner", "plan_date": "plan_date"}


def _plans_found(model, record) -> dict:
    """What the plans' title blocks state (title_block.from_plans, cached per source set), or {} when the project has no
    plans on this server. Read-only."""
    return _plans_info(model, record).get("found") or {}


def _plans_offices(model, record) -> list:
    """The office addresses the plans' design-team directory prints (title_block.office_addresses): never the jobsite."""
    return _plans_info(model, record).get("offices") or []


def _plans_info(model, record) -> dict:
    try:
        import store
        import title_block
        pid = (record or {}).get("id") or getattr(model, "project_id", "")
        folder = store.PROJECTS_DIR / str(pid) if pid else None
        if folder is None or not (folder / "source").is_dir() or not any((folder / "source").glob("*.pdf")):
            return {}
        return title_block.from_plans(folder) or {}
    except Exception:  # noqa: BLE001 - the proposal still prints; the field is left off instead
        log.debug("plans read for the proposal header failed", exc_info=True)
        return {}


def lead_trades(trades, settings=None) -> list[str]:
    """`trades` (catalog ids, each once) with the company's main trade first (settings.primary_trade while it is one of
    its trades, else the first trade it picked), then the company's other trades in its order, then the rest as they
    came. A flooring company's proposal names flooring first (retest 2026-12-16, item 1: "Drywall & framing, Doors —"
    on a flooring job)."""
    import trade_catalog
    settings = settings or {}
    picked = [str(t) for t in settings.get("trades_in_scope") or [] if str(t or "").strip()]
    primary = trade_catalog.company_primary(settings.get("primary_trade"), picked)
    order = [primary] + picked if primary else picked
    same = lambda a, b: str(a).strip().lower() == str(b).strip().lower() or (  # noqa: E731
        (x := trade_catalog.find(a)) is not None and x is trade_catalog.find(b))
    rank = lambda t: next((i for i, o in enumerate(order) if same(t, o)), len(order))  # noqa: E731
    trades = list(dict.fromkeys(t for t in trades or [] if t))
    return sorted(trades, key=lambda t: (rank(t), trades.index(t)))


def _scope_line(conditions, trade_label, material_out, labor_out, record=None, settings=None) -> str:
    """The scope sentence after the trades: the kinds of work, unless they only repeat the trades (a roofing and
    electrical bid read "Roofing, Electrical — Roofing, Electrical."), then what is furnished and installed: every item
    the price carries, by name, one group per trade in the order the sentence names the trades, the groups apart by a
    semicolon ("Roofing, Electrical — A, B and C; D and E"), so no trade is named twice. Never "… and 2 other items"
    (e2e round 3): the GC reads the whole scope, named."""
    types = list(dict.fromkeys(c["type"] for c in conditions if c["type"]))
    label = str(trade_label or "").lower()
    trades = lead_trades([c.get("bid_trade") for c in conditions], settings)
    if len(trades) > 1 and types and not all(t.lower() in label for t in types):
        # more than one trade: each trade's kinds under its own name, so a header never names one trade over another's
        # lines ("Division 9 flooring: luxury vinyl tile, carpet tile; Doors: Solid core wood door", item 19)
        from project_scope import trades_in_words
        groups = []
        for t in trades:
            own = trades_in_words([t])
            # each condition by its kind, else its own name, never the trade's name again ("Drywall & framing: Drywall &
            # framing"); a condition nothing names is left out (unnamed_scope says why)
            words = list(dict.fromkeys(
                next((w for w in (c["type"], c.get("name"), c.get("product")) if w and w.lower() != own.lower()), "")
                for c in conditions if c.get("bid_trade") == t))
            words = [w for w in words if w]
            groups.append(f"{own}: {', '.join(words)}" if words else own)
        rest = list(dict.fromkeys(c["type"] for c in conditions if not c.get("bid_trade") and c["type"]))
        return "; ".join(groups + ([", ".join(rest)] if rest else []))
    if types and not all(t.lower() in label for t in types):
        return ", ".join(types)
    tags = list(dict.fromkeys(c["tag"] for c in conditions))
    if tags and not types:
        return ", ".join(tags)
    packages = {p.get("id"): (p.get("label") or display_name(p.get("trade") or "")) for p in (record or {}).get("work_packages") or []
                if isinstance(p, dict)}
    groups: dict[str, list[str]] = {}
    for line in list(material_out or []) + list(labor_out or []):     # what is furnished first, then labor-only items
        name = str(line.get("item") or "").strip()
        if not name:
            continue
        trade = (line.get("package_label") or packages.get(line.get("work_package_id"))
                 or (display_name(line["trade"]) if line.get("trade") else ""))
        items = groups.setdefault(str(trade or "").strip(), [])
        if name not in items:
            items.append(name)
    if not groups:
        return "as itemized in the cost breakdown"

    def at(trade):   # where the trade sentence names it (a trade it does not name, e.g. project costs, goes last)
        i = label.find(trade.lower()) if trade else -1
        return i if i >= 0 else len(label) + 1
    return "; ".join(trades_words(items) for _, items in sorted(groups.items(), key=lambda kv: at(kv[0])))


def _day(text) -> date | None:
    try:
        return date.fromisoformat(str(text or "").strip()[:10])
    except ValueError:
        return None


def proposal_expiration(record: dict, days: int, today: date | None = None) -> tuple[str, bool]:
    """(the date the proposal expires, whether a typed date falls before the bid is due). Blank: the bid due date, or
    today when that is later, plus the company's validity days (live test #63: today + 30 read Jan 13 on a bid due
    Jan 15, with no warning)."""
    today = today or date.today()
    due = _day(record.get("bid_due_date"))
    typed = str(record.get("bid_expiration_date") or "").strip()
    if typed:
        at = _day(typed)
        return typed, bool(due and at and at < due)
    return (max(today, due or today) + timedelta(days=days)).isoformat(), False


def build_context(model, record: dict | None, settings: dict | None, priced: dict | None = None) -> dict:
    """Pure assembly of everything the proposal prints. Totals come VERBATIM from
    ``pricing.price_model`` — the single source; this module never re-derives a dollar."""
    record = record or {}
    settings = settings or {}
    import bid_freeze
    if priced is None:
        model, priced, saved_settings = bid_freeze.context_for(model.project_id, model=model)
        if priced.get("freeze"):
            settings = saved_settings
    totals = priced["totals"]
    currency = priced.get("currency") or "USD"
    pm = getattr(model, "project_meta", None)

    # Internal review notes. They used to print in the client document's General notes ("this document is NOT a real
    # bid"); now they are the readiness panel's open items (bid_gate.py) and print only on an Internal draft. `warnings`
    # keeps each note's sentence; `issues` is the same truth, structured: key, severity (block = no client document
    # until it is fixed; warn = shown before export, the estimator decides), and where to fix it.
    warnings: list[str] = []
    issues: list[dict] = []

    def issue(key: str, severity: str, label: str, detail: str, fix: str = "estimate", items=None, **extra) -> None:
        issues.append({"key": key, "severity": severity, "label": label, "detail": detail, "fix": dict(FIX[fix]),
                       **({"items": list(items)} if items else {}), **extra})

    if priced.get("freeze") and not priced["freeze"].get("verified"):
        warnings.append("Submitted bid seal does not match — restore the audited file before sending.")
        issue("bid_seal", "block", "Submitted bid seal", warnings[-1], "audit")
    if priced.get("library_unavailable"):
        warnings.append("The company cost library could not be read — these prices are incomplete. Restore it before sending.")
        issue("cost_library", "block", "Company cost library", warnings[-1], "library")
    placeholder =bool(priced.get("stub_lines", priced.get("stub")))
    placeholder_lines=list(dict.fromkeys(
        f"{line.get('finish_tag') or line.get('scope_item_ref') or 'Estimate'}: {line.get('item') or line.get('id')}"
        for line in priced['lines'] if line.get('matched_by')=='stub'))
    if placeholder_lines:warnings.append('Placeholder-priced lines: '+ '; '.join(placeholder_lines))
    if placeholder:
        warnings.append(f"Pricing source is the {_money(1, currency)} stub — this document is NOT a real bid.")
    if placeholder or placeholder_lines:
        shown = ", ".join(placeholder_lines[:4]) + ("…" if len(placeholder_lines) > 4 else "")
        issue("placeholder_prices", "block", "Placeholder prices",
              (f"{_pl(len(placeholder_lines), 'line')} {'is' if len(placeholder_lines) == 1 else 'are'} priced at the {_money(1, currency)} placeholder ({shown}). "
               if placeholder_lines else f"Every price is the {_money(1, currency)} placeholder. ")
              + "Enter real prices before this goes to a client.", items=placeholder_lines)

    # ── the materials + quantities table (per condition), and its status notes (never "Allowance" on a price) ──
    products_by_id = {p.id: p for p in getattr(model, "products", []) or []}
    finish_by_scope: dict[str, list[dict]] = {}
    lines_by_scope: dict[str, list[dict]] = {}
    for ln in priced["lines"]:
        if ln.get("scope_item_ref"):
            lines_by_scope.setdefault(ln["scope_item_ref"], []).append(ln)
        if ln.get("role") == "finish" and ln.get("scope_item_ref"):
            finish_by_scope.setdefault(ln["scope_item_ref"], []).append(ln)
    sold = ({line['id']: line for line in component_sell_lines(priced)}
            if totals.get('pricing_engine') == 'stack' or per_line(totals) else {})

    conditions = []
    # the schedule prints to the hundredth where the itemized lines do (another trade's bid; template_fields `precise`)
    precise_q = bool(any(getattr(x, "trade", "") for x in getattr(model, "scope_items", []) or [] if not getattr(x, "excluded", False))
                     or model.units_system == "metric")
    shell_ids = set()   # untagged spec shells — "an untagged scope item is not a scope item"
    schedule = _schedule_rows(model)
    rooms_by_id = {getattr(r, "id", ""): r for r in getattr(model, "rooms", []) or []}
    unassigned = []     # floor carried under UNASSIGNED FLOOR: blocks the client copy and never prints
    scope_tags = {tag_key(t) for x in getattr(model, "scope_items", []) or []
                  if not wordy(t := getattr(x, "finish_tag", ""))} - {""}
    # a condition made from a schedule row is named by the schedule's own words (QA 2026-12-15: doors, windows and GWB
    # were "named by no item" and left out; LVP printed as "luxury vinyl tile"); frontend lib/proposalScope.js the same
    printed = _schedule_names(getattr(model, "project_id", "") or record.get("id"), priced)
    from project_scope import suite_packages as _suite_packages
    flooring_job = bool(_suite_packages(record, "flooring"))
    package_trade = {p.get("id"): p.get("trade") or "" for p in record.get("work_packages") or [] if isinstance(p, dict)}
    import trade_catalog
    company_floors = any(trade_catalog.find(t) is not None and trade_catalog.find(t) is trade_catalog.find("flooring")
                         for t in settings.get("trades_in_scope") or [])
    # each finish code's printed words (its schedule or legend row), for a condition whose own row only names a code
    legend = {k: w for k, row in schedule.items() if (w := client_words(_schedule_product(row))) and not _is_code(w, scope_tags)}
    for si in getattr(model, "scope_items", []) or []:
        if getattr(si, "excluded", False) or getattr(si, "alternate_only", False):
            continue
        if is_unassigned(getattr(si, "finish_tag", "")):
            shell_ids.add(si.id)
            if _measures(si, model.units_system) != "—":
                unassigned.append(si)
            continue
        # Row-assigned alternates may occupy their own condition even without
        # the canvas-level flag. Their scope is not part of the base proposal.
        if si.buildup and all(row.alternate for row in si.buildup) and not lines_by_scope.get(si.id):
            continue
        if not (si.finish_tag or "").strip():
            shell_ids.add(si.id)   # keep out of the tables AND the notes — blank-tag rows read as errors
            continue
        prod = products_by_id.get(si.product_ref) if getattr(si, "product_ref", None) else None
        product = " ".join(x for x in (getattr(prod, "manufacturer", ""), getattr(prod, "name", "")) if x).strip()
        row = schedule.get(tag_key(si.finish_tag))
        if not product or tag_key(product) == tag_key(si.finish_tag):
            product = _schedule_product(row)
        if _is_code(product, scope_tags):   # a schedule row that only names a type code ("WALL-1") is not a product
            product = ""
        named = "" if product or _is_code(printed.get(si.id, ""), scope_tags) else printed.get(si.id, "")
        # no words of its own row or its schedule's: the legend's for the same finish (the indexer's schedule row says
        # "LVT", the legend under LVP prints LUXURY VINYL PLANK: QA 2026-12-15 printed "Luxury vinyl tile")
        legend_others: list[str] = []
        if not product and not named:
            named, legend_others = legend_words(si.finish_tag, legend)
        product = product or named
        rooms = _rooms_of(si, rooms_by_id)
        areas = areas_text(rooms, getattr(row, "location", "") if row is not None else "")
        allowance = None
        mine = lines_by_scope.get(si.id, [])
        # a line left out on its own (pricing left_out) makes the condition work by others only when every line of it is
        # left out; a condition whose other lines still price keeps them in the bid and lists the left-out one as excluded
        all_out = bool(mine) and all(ln.get("by_others") for ln in mine)

        def others(ln) -> bool:
            return bool(ln.get("by_others")) and (all_out or not ln.get("left_out"))
        if any(ln.get("responsibility_pending") for ln in mine):
            allowance = _RESPONSIBILITY
        elif any(others(ln) for ln in mine):
            allowance = _BY_OTHERS
        for ln in finish_by_scope.get(si.id, []):
            if ln.get("responsibility_pending"):
                allowance = _RESPONSIBILITY
            elif others(ln):
                allowance = _BY_OTHERS
            elif ln.get("price_tbd"):
                allowance = _SELECTION
                warnings.append(f"{si.finish_tag}: material not yet selected — not in the total until it is priced.")
            elif ln.get("by_owner"):
                allowance = "Material by owner (OFCI) — install only"
        # Does the price carry this condition? A measured condition with no dollar on any of its own lines (a count
        # whose lines never priced, a condition with no estimate lines at all) must not read as included work.
        own = [ln for ln in lines_by_scope.get(si.id, []) if not ln.get("by_others")]
        carried = allowance not in (_RESPONSIBILITY, _BY_OTHERS, _SELECTION) and any(
            isinstance(ln.get("extended"), (int, float)) and ln["extended"] > 0 and not ln.get("responsibility_pending")
            for ln in own)
        ft = getattr(si, "flooring_type", None)
        ft_txt = (ft.value if hasattr(ft, "value") else str(ft or "")).replace("_", " ")
        ft_code = ft_txt in _FLOORING_CODE_WORDS     # "lvt" / "vct" are internal codes, never client language (novice pass)
        # the type's code word is a guess at the tag ("lvt" for every vinyl): the tag's own letters say more (LVP: plank)
        lettered = _letters_kind(si.finish_tag) if ft_code else ""
        ft_txt = lettered if lettered and lettered != _FLOORING_CODE_WORDS[ft_txt] else _FLOORING_CODE_WORDS.get(ft_txt, ft_txt)
        ft_txt = _FLOORING_TYPE_WORDS.get(ft_txt, ft_txt)
        # what the condition is, by name (e2e round 4: Materials & Quantities printed bare tags, R-100 … with only an
        # item added in the estimate named): its material line's item, else its first line's, as the itemized lines name it
        # (R8: its finish line, never its adhesive or a review note — "LVT Adhesive — not named in reviewed condition
        # evidence" printed as client scope)
        kind = display_name(si.trade) if si.trade else ("" if ft_txt in ("other", "unknown") else ft_txt)   # "other" is internal taxonomy, not client language
        if not kind:   # the schedule's category, else what the tag's letters name (TL → tile): never a bare code
            kind = (str(getattr(row, "type", "") or "").replace("-", " ").strip() if row is not None else "") or _tag_kind(si.finish_tag)
            kind = "" if kind in ("other", "unknown") else kind
        if contradicts(kind, legend_others):   # "luxury vinyl tile" from the code where the legend says plank
            kind = ""
        # an unpriced condition is named by its main item like a priced one: its build-up's rows when no estimate line
        # names it (tester 2026-12-15: Fill from the scope printed "General" and "Doors" for unpriced conditions)
        rows = [r for r in (getattr(si, "buildup", None) or []) if not getattr(r, "alternate", "")]
        name = main_item(finish_by_scope.get(si.id, []) + own + rows, si.finish_tag, scope_tags)
        if not name:   # "TL1 / TL1", "WALL-1", only an adhesive: a line named only by its tag or a code, the kind says more
            name = "" if product else kind
        # a trade code that is the material's common abbreviation ("GWB": gypsum board), for a condition nothing names
        if not product and si.trade and name == kind and (spelled := _SPELLED.get(re.sub(r"\d+[A-Z]?$", "", tag_key(si.finish_tag)), "")):
            product = named = spelled
        by_item = bool(not product and (si.trade or (ft_code and kind == ft_txt) or not kind) and name and name != kind)   # kind is only the trade's label, or a code's words
        # a trade condition nothing names is left out of the scope: its kind is the trade's (work package's) name, and a
        # group's name ("General", "Doors") is never an inclusion; the pre-flight says why (unnamed_scope below)
        unnamed = bool(not product and si.trade and not by_item)
        # the condition's own item names its kind more fully ("Carpet tile 24x24" for carpet tile): the scope says the item,
        # as Materials & Quantities and the amounts tables do (retest 2026-12-16, item 9: one name per item)
        fuller = bool(not product and not by_item and kind and name and name.lower() != kind.lower()
                      and kind.lower() in name.lower())
        # the trade its own lines are bid under: its own trade, else its work package's, else flooring on a flooring job;
        # "general" is no trade a GC reads (live test 2026-12-15, item 19: a flooring
        # job's scope read "Doors — luxury vinyl tile, carpet tile, ceramic, Doors")
        # (retest 2026-12-16, item 1: a flooring job's finishes from the finish schedule sat in the General package, whose
        # trade "general" stopped the fallback, and on a job with no Flooring package a finish with a flooring type had
        # no trade at all: "Drywall & framing, Doors — …; luxury vinyl tile, carpet tile", flooring never named)
        wp = getattr(si, "work_package_id", "") or next((ln.get("work_package_id") for ln in mine if ln.get("work_package_id")), "")
        own_package = package_trade.get(wp) if package_trade.get(wp) != "general" else ""
        # (a finish with a flooring type is flooring when the company bids flooring; another trade's company keeps its own
        # label on a General job)
        floor_kind = company_floors and ft_txt not in ("", "other", "unknown")
        bid_trade = si.trade or own_package or ("flooring" if flooring_job or floor_kind else "")
        conditions.append({
            "tag": si.finish_tag, "name": "" if name and product and name.lower() == product.lower() else name,
            "bid_trade": "" if bid_trade == "general" else bid_trade,
            # on the estimate now: measured, or a line of its own with a quantity (a condition deleted on the canvas keeps its
            # scope item, measured at nothing, and printed in Scope and Materials & Quantities: item 19's "ceramic")
            "in_estimate": (_measures(si, model.units_system) != "—"
                            or any(not ln.get("needs_qty") and float(ln.get("qty") or 0) > 0 for ln in mine)),
            "scope_item_ref": si.id, "trade": si.trade or _blank_trade(record),
            "work_package_id": getattr(si, "work_package_id", ""),
            "type": kind,
            "rooms": rooms, "areas": areas,
            # no product from a schedule: the condition's own item names the work ("GRC-020 Vapor retarder 10 mil"), never
            # the bare trade ("GRC-020 Concrete" x17 on a concrete bid, concrete trade check 2026-11-21); a finer kind from
            # the flooring type or schedule ("CPT-1 carpet tile") still reads as before
            # (a trade's label is no kind to add to its product: "Solid core wood door 3'-0 x 6'-8 flush Doors", retest item 5)
            "scope_text": "" if unnamed else scope_text(si.finish_tag, product or (name if by_item or fuller else ""),
                                                        "" if by_item or fuller or named or si.trade else kind, areas),
            "product": product or None,
            "allowance": allowance,
            "quantities": _measures(si, model.units_system, precise=precise_q),
            "carried": carried,
            # the price leaves it out: work by others (every line left out), or a duct the HVAC model could not size and
            # nothing prices — never an inclusion (tester 2026-12-15)
            "left_out": not carried and (allowance == _BY_OTHERS or bool(_NEEDS_SIZE.search(si.finish_tag or ""))),
            # …and off the Scope too: every line left out (listed under Exclusions), or an unsized duct nothing prices
            "dropped": not carried and ((bool(mine) and all(ln.get("left_out") for ln in mine))
                                        or bool(_NEEDS_SIZE.search(si.finish_tag or ""))),
            "primary": _primary_measure(si, model.units_system),
        })
    for c in conditions:
        # the one name the client copy gives the condition: its scope bullet's words. A condition its scope cannot name has
        # none: its only words are its group's ("General", "Doors"), or nothing at all, and the client copy prints neither
        # (W10 c, d: Materials & Quantities printed "General | General" twice and a blank row of 3 EA, Exclusions "General —
        # by others"); the pre-flight names it by its tag (unnamed_scope)
        c["client_name"] = client_words(c["scope_text"].split(":")[0]) if c["scope_text"] else ""
    unnamed_tags = list(dict.fromkeys(c["tag"] for c in conditions if not c["scope_text"]))
    # one the price carries BLOCKS the client copy, as unassigned quantities do (owner, W10 d): its money is in the total
    # while the scope, the quantities and the exclusions cannot name it, and a tag is never client scope. Each names its
    # estimate line, where "Description on the proposal" names the item (bid_gate → the workspace's one click). One
    # nothing prices only warns: the unpriced-line check holds it on its own.
    priced_unnamed = [c for c in conditions if not c["scope_text"] and c["carried"] and not c["dropped"]]
    # (live check of c95e4050c: the block named an unpriced D-2 "priced in the bid": the block names the priced ones only,
    # the warning the rest; each under its own key, so the readiness list shows both)
    priced_tags = list(dict.fromkeys(c["tag"] for c in priced_unnamed))
    unpriced_tags = [t for t in unnamed_tags if t not in priced_tags]
    if priced_tags:
        shown = ", ".join(priced_tags[:6]) + ("…" if len(priced_tags) > 6 else "")
        one = len(priced_tags) == 1
        main_line = lambda c: next((ln for r in MAIN_ROLES for ln in finish_by_scope.get(c["scope_item_ref"], [])
                                    + lines_by_scope.get(c["scope_item_ref"], []) if ln.get("role") == r),
                                   next(iter(lines_by_scope.get(c["scope_item_ref"], [])), None))
        lines = [{"id": ln["id"], "tag": c["tag"]} for c in priced_unnamed if (ln := main_line(c))]
        issue("unnamed_scope", "block", "Scope with no item named",
              f"{shown}: priced in the bid, but no item names {'this condition' if one else 'these conditions'}, so "
              f"the client copy cannot say what {'it is' if one else 'they are'} (a tag or a trade's name is never "
              "client scope). Name the item in its estimate line's Description on the proposal, or price it from a "
              "Library item. The Internal draft still downloads.",
              items=priced_tags, **({"lines": list({x["id"]: x for x in lines}.values())} if lines else {}))
        warnings.append(issues[-1]["detail"])
    if unpriced_tags:
        shown = ", ".join(unpriced_tags[:6]) + ("…" if len(unpriced_tags) > 6 else "")
        one = len(unpriced_tags) == 1
        issue("unnamed_scope_unpriced" if priced_tags else "unnamed_scope", "warn", "Scope with no item named",
              f"{shown}: no item names {'this condition' if one else 'these conditions'}, so "
              f"{'it is' if one else 'they are'} left out of the proposal's scope (a trade's name is "
              "never an inclusion). Price each from a Library item or name its finish, or type the inclusion yourself.",
              items=unpriced_tags)
    if unassigned:
        shown = ", ".join(f"{_measures(si, model.units_system)}" for si in unassigned[:4])
        issue("unassigned_quantities", "block", "Unassigned quantities",
              f"{shown} measured under {UNASSIGNED_LABEL} has no finish. Assign each area to its finish tag (or exclude "
              "it) — unassigned quantities never print on a client proposal and are not in the total.", "canvas",
              items=[f"{si.finish_tag} ({_measures(si, model.units_system)})" for si in unassigned])
        warnings.append(issues[-1]["detail"])
    selection = [c["tag"] for c in conditions if c["allowance"] == _SELECTION]
    if selection:
        issue("selection_pending", "warn", "Selections pending",
              f"{_pl(len(selection), 'material selection')} {'is' if len(selection) == 1 else 'are'} not priced yet ({', '.join(selection[:6])}"
              + ("…" if len(selection) > 6 else "") + "). The proposal says so beside each one; they are not in the total.",
              items=selection)
    # "11 EA included at $0": measured work the price does not carry. The client proposal lists as inclusions only
    # what the price carries, and the readiness panel blocks a client document until these are priced or excluded.
    # A condition whose own line has no price at all is reported once, as an unpriced line (below), not twice.
    # (a line left out as work by others counts here as it did unpriced: its condition is not "included at $0" for it)
    unrated = {l.get("scope_item_ref") for l in priced["lines"] if l.get("extended") is None and not l.get("needs_qty")
               and not l.get("by_owner") and (not l.get("by_others") or l.get("left_out"))}
    zero = [c for c in conditions if not c["carried"] and c["quantities"] != "—" and c["scope_item_ref"] not in unrated
            and c["allowance"] not in (_RESPONSIBILITY, _BY_OTHERS, _SELECTION)]
    if zero:
        units = {c["primary"][1] for c in zero if c["primary"]}
        head = (f"{_qty(sum(c['primary'][0] for c in zero))} {next(iter(units))}" if len(units) == 1
                and all(c["primary"] for c in zero) else _pl(len(zero), "condition"))
        issue("included_at_zero", "block", "Measured work with no price",
              f"{head} included at {_money(0, currency)}: "
              + ", ".join(f"{c['tag']} ({c['quantities']})" for c in zero[:6]) + ("…" if len(zero) > 6 else "")
              + ". Price them, or exclude them from the bid, so the scope matches the price.",
              items=[c["tag"] for c in zero])

    # ── itemized breakdown, sell-level (see module docstring) ──
    # Shell-item lines and quantity-less lines stay OFF the tables — a row of dashes on a
    # client document reads as unfinished work. Their truth lives in General Notes instead.
    def _printable(l):
        return not l.get("needs_qty") and l.get("scope_item_ref") not in shell_ids
    labor_lines = [l for l in priced["lines"] if l.get("role") == "labor" and not l.get("by_others") and _printable(l)
                   and not l.get("installed")]
    material_lines = [l for l in priced["lines"]
                      if l.get("role") != "labor" and not l.get("by_owner") and not l.get("by_others") and _printable(l)
                      and not l.get("installed")]
    if sold:
        labor_out = [dict(sold[line['id']]) for line in labor_lines]
        material_out = [dict(sold[line['id']]) for line in material_lines]
    else:
        labor_out = _scaled(labor_lines, totals["labor_cost"], totals["labor_bid"])
        material_out = _scaled(material_lines, totals["material_cost"], totals["hard_material_bid"])
    # installed prices (labor and material in one price) print with the materials, each at its installed sell
    material_out += [{**l, "item": f"{l.get('item')} (installed)"} for l in _installed_sell(priced)]
    # each line by its plain name, never the condition's tag or a code ("GWB", "LVT", "DR-A 3-0x6-8" printed as the items of
    # the amounts tables: retest 2026-12-16, item 5): a line named only by its tag takes its condition's own name
    cond_names = {c["scope_item_ref"]: c["client_name"] for c in conditions}
    cond_kinds = {c["scope_item_ref"]: c["type"] for c in conditions}
    for out in (labor_out, material_out):
        for l in out:
            # its "Description on the proposal" first, as the scope names the condition by it (main_item)
            item = _client_item(line_name(l))
            ref, tag = l.get("scope_item_ref"), str(l.get("finish_tag") or "")
            if ref in cond_names and tag and not wordy(tag):
                item = (plain_name(item, tag, cond_names[ref], scope_tags)
                        or plain_name(item, tag, cond_kinds.get(ref) or "", scope_tags) or item)
            l["item"] = item
    # A material bought with waste prints what it was bought for (e2e round 3: Materials printed TPO "4,043.00 sf" while
    # the quantities schedule printed "3,675 SF", nothing relating them): its measured quantity and its waste ride beside
    # it ("3,675.45 sf measured + 10% waste"), only where the line's quantity IS measured × (1 + waste) in its own unit.
    est_by_id = {ln.id: ln for ln in getattr(model, "estimate_lines", []) or []}
    for l in material_out:
        net, waste = l.get("base_qty"), l.get("waste_pct")
        if waste is None and l.get("id") in est_by_id:
            el = est_by_id[l["id"]]
            net, waste = getattr(el, "base_qty", None), getattr(el, "waste_pct", 0)
        qty = l.get("qty")
        if (isinstance(net, (int, float)) and net > 0 and isinstance(waste, (int, float)) and waste > 0
                and isinstance(qty, (int, float)) and abs(qty - net * (1 + waste)) <= 0.011 + 1e-6 * qty):
            l["net_qty"], l["waste_pct"] = float(net), float(waste)
        else:
            l.pop("net_qty", None)
    if model.units_system == "metric":
        # a metric project's itemized lines in m² / m / m³ (QA: "71.36 sy" on a metric proposal): the quantity and its
        # unit convert, the unit price the other way, so each amount is the same dollars
        import export_units
        for out in (labor_out, material_out):
            for l in out:
                unit = l.get("unit")
                if not export_units.factor(unit):
                    continue
                for field in ("qty", "net_qty", "base_qty"):
                    if isinstance(l.get(field), (int, float)):
                        l[field] = export_units.qty(l[field], unit, "metric")[0]
                for field in ("unit_price", "sell_unit_price"):
                    if isinstance(l.get(field), (int, float)):
                        l[field] = export_units.price(l[field], unit, "metric")
                l["unit"] = export_units.unit_label(unit, "metric")
                l.pop("qty_typed", None)   # a converted quantity prints as every converted one does, to the hundredth
                l.pop("base_qty_typed", None)
    # Every priced item's measured quantity is on the quantities schedule (e2e round 3: R-110, a line added from the
    # library, was priced in Labor and Materials but missing from it). A condition prints its takeoff; a line added in
    # the estimate prints its own quantity (before waste), with its code, trade and name.
    added_items = []
    by_addon: dict[str, list[dict]] = {}
    for l in priced["lines"]:
        if l.get("addon") and l.get("addon_id") and not l.get("by_owner") and not l.get("by_others"):
            by_addon.setdefault(l["addon_id"], []).append(l)
    packages = {p.get("id"): (p.get("label") or display_name(p.get("trade") or "")) for p in record.get("work_packages") or []
                if isinstance(p, dict)}
    from markup import typed_places
    for parts in by_addon.values():
        if not any(isinstance(p.get("extended"), (int, float)) for p in parts):
            continue
        item = next((p for p in parts if p.get("addon_part") == "item"), parts[0])
        qty = item.get("base_qty") if isinstance(item.get("base_qty"), (int, float)) else item.get("qty")
        if not isinstance(qty, (int, float)):
            continue
        # a typed quantity (before waste: a library line's typed net) prints with its typed decimals (owner E2)
        typed = item.get("base_qty_typed") if isinstance(item.get("base_qty"), (int, float)) else item.get("qty_typed")
        places = typed_places(qty) if typed else None
        qty, unit = qty, item.get("unit")
        if model.units_system == "metric":
            import export_units
            qty, unit = export_units.qty(qty, unit, "metric")
            places = None
        # its Description on the proposal first, the name the estimate shows and the amounts tables print (one name)
        added_items.append({"tag": item.get("code") or "", "item": _client_item(line_name(item)),
                            "type": packages.get(item.get("work_package_id")) or "",
                            "quantities": f"{_qty(qty, precise_q, unit, places)} {unit if unit in ('m', 'm²', 'm³') else str(unit or '').upper()}".strip()})
    # Priced lines kept off the itemized tables (untagged scope) are still in the
    # totals. Say how much, instead of folding their cost into a printed line.
    unitemized = {"labor": 0.0, "material": 0.0}
    for l in priced["lines"]:
        if (_printable(l) or not isinstance(l.get("extended"), (int, float))
                or l.get("by_owner") or l.get("by_others") or l.get("installed")):
            continue
        role = "labor" if l.get("role") == "labor" else "material"
        if sold:
            amount = (sold.get(l["id"]) or {}).get("extended") or 0.0
        else:
            cost, bid = ((totals["labor_cost"], totals["labor_bid"]) if role == "labor"
                         else (totals["material_cost"], totals["hard_material_bid"]))
            amount = l["extended"] * (bid / cost if cost else 1.0)
        unitemized[role] += amount
    unitemized = {k: round(v, 2) for k, v in unitemized.items()}
    if any(unitemized.values()):
        parts = [f"{name} {_money(unitemized[key], currency)}" for key, name in (("labor", "labor"), ("material", "materials"))
                 if unitemized[key]]
        warnings.append("Untagged scope is included in the totals but not itemized below ("
                        + " and ".join(parts) + "). Tag those conditions to itemize them.")
        issue("unitemized", "warn", "Untagged scope", warnings[-1], "scope")
    # A line with no quantity is one of two things. Its condition was never measured: "no measured quantity". Its
    # condition WAS measured, but nothing turns that measure into this line's quantity (no build-up row for its basis,
    # no stated quantity, no price to buy it by): saying "no measured quantity" there sent people to re-measure a
    # takeoff that was fine (QA). Each is said in its own words.
    scope_of = {si.id: si for si in getattr(model, "scope_items", []) or []}

    def _measured_for(line) -> bool:
        """The line's own basis is measured on its condition (or it has no measured basis and the condition measured
        something): what is missing is the build-up or the price, not the takeoff."""
        si = scope_of.get(line.get("scope_item_ref"))
        m = getattr(si, "measure", None)
        if m is None:
            return False
        basis = str(line.get("basis") or "")
        value = getattr(m, basis, None) if basis and hasattr(m, basis) else None
        if not isinstance(value, (int, float)) or isinstance(value, bool) or value <= 0:
            return False
        # a line sold by length on an area basis (a seam rod on a measured floor) still needs its own length measured
        unit = str(line.get("unit") or "").strip().lower()
        dim = "area" if unit in ("sf", "sq ft", "sqft", "sy", "sq yd", "m2", "m²") else "length" if unit in ("lf", "ft", "m") else ""
        want = "area" if basis.endswith("_sf") else "length" if basis.endswith("_lf") else ""
        return not dim or not want or dim == want
    # (a line left out as work by others needs no quantity: it prints under Exclusions)
    flagged = [l for l in priced["lines"] if l.get("needs_qty") and l.get("scope_item_ref") not in shell_ids
               and not l.get("left_out") and not l.get("by_others") and not l.get("by_owner")]
    no_buildup = list(dict.fromkeys(_client_item(l["item"]) for l in flagged if _measured_for(l)))
    needs_qty = list(dict.fromkeys(          # de-dupe: one sundry can flag on three conditions
        _client_item(l["item"]) for l in flagged if not _measured_for(l)))
    needs_qty = [x for x in needs_qty if x not in no_buildup]
    # an in-scope line with no quantity holds the client copy: give it a quantity, or leave it out as by others so the
    # proposal lists it under Exclusions (the one click, never applied by itself). The Internal draft stays available
    # (Michael 2026-12-18: a "client-ready" proposal silently omitted it, with no exclusion line).
    def _leave_out(pred):
        keys = list(dict.fromkeys(l["line_key"] for l in flagged if pred(l) and l.get("line_key") and not l.get("addon")
                                  and not str(l.get("id") or "").startswith("SUB")))
        return {"action": {"kind": "leave_out_no_quantity", "keys": keys, "count": len(keys)}} if keys else {}
    if no_buildup:
        shown = ", ".join(no_buildup[:4]) + ("…" if len(no_buildup) > 4 else "")
        one = len(no_buildup) == 1
        warnings.append(f"{_pl(len(no_buildup), 'item')} {'has' if one else 'have'} no price or build-up to turn the measured "
                        f"quantity into {'its' if one else 'their'} own, and {'is' if one else 'are'} not in the total ({shown}). "
                        "Add the build-up row or a price in the Estimate tab.")
        issue("no_buildup", "block", "Price or build-up missing", warnings[-1], items=no_buildup,
              **_leave_out(_measured_for))
        for offset in range(4, len(no_buildup), 4):
            warnings.append("Additional items with no price or build-up, excluded from the total: " + ", ".join(no_buildup[offset:offset + 4]) + ".")
    if needs_qty:
        shown = ", ".join(needs_qty[:4]) + ("…" if len(needs_qty) > 4 else "")
        warnings.append(f"{_pl(len(needs_qty), 'item')} {'carries' if len(needs_qty) == 1 else 'carry'} no measured quantity and {'is' if len(needs_qty) == 1 else 'are'} not in the total ({shown}).")
        issue("unmeasured", "block", "Quantities missing", warnings[-1], items=needs_qty,
              **_leave_out(lambda l: not _measured_for(l) and _client_item(l["item"]) not in no_buildup))
        for offset in range(4, len(needs_qty), 4):
            warnings.append("Additional unmeasured items excluded from the total: " + ", ".join(needs_qty[offset:offset + 4]) + ".")
    # No keyed price = NOT in the total, and the document must say so. The engine
    # no longer invents a role/category rate (2026-08-25), so an unmatched line
    # here is a real hole in the bid, not a cosmetic blank.
    unpriced = list(dict.fromkeys(
        _client_item(l["item"]) for l in priced["lines"]
        if l.get("extended") is None and not l.get("needs_qty")
        and not l.get("by_owner") and not l.get("by_others") and not l.get("price_tbd")
        and not l.get("responsibility_pending")
        and l.get("scope_item_ref") not in shell_ids))
    if unpriced:
        shown = ", ".join(unpriced[:4]) + ("…" if len(unpriced) > 4 else "")
        warnings.append(f"{_pl(len(unpriced), 'item')} {'has' if len(unpriced) == 1 else 'have'} NO PRICE on file and {'is' if len(unpriced) == 1 else 'are'} not in the total ({shown}) — this is not a complete bid until they are priced.")
        # the one click the gate offers (never applied by itself): leave these lines out of the bid as work by others,
        # listed under Exclusions; Undo, or putting them back, returns them as they are. Estimate lines only (an add-on
        # line is priced on the estimate, where it was typed).
        keys = list(dict.fromkeys(
            l["line_key"] for l in priced["lines"]
            if l.get("line_key") and not l.get("addon") and not str(l.get("id") or "").startswith("SUB")
            and l.get("extended") is None and not l.get("needs_qty")
            and not l.get("by_owner") and not l.get("by_others") and not l.get("price_tbd")
            and not l.get("responsibility_pending") and l.get("scope_item_ref") not in shell_ids))
        issue("unpriced", "block", "Unpriced lines", f"{_pl(len(unpriced), 'line')} {'has' if len(unpriced) == 1 else 'have'} no price and {'is' if len(unpriced) == 1 else 'are'} not in the total ({shown}).",
              items=unpriced, **({"action": {"kind": "leave_out_unpriced", "keys": keys, "count": len(keys)}} if keys else {}))
        for offset in range(4, len(unpriced), 4):
            warnings.append("Additional unpriced items excluded from the total: " + ", ".join(unpriced[offset:offset + 4]) + ".")
    pending = [l for l in priced["lines"] if l.get("responsibility_pending")]
    if pending:
        warnings.append(f"{_pl(len(pending), 'component')} {'has' if len(pending) == 1 else 'have'} unresolved responsibility and {'is' if len(pending) == 1 else 'are'} not in the priced total. Resolve their scope ownership before bidding.")
        issue("responsibility", "block", "Who furnishes it", warnings[-1],
              items=list(dict.fromkeys(_client_item(l.get("item")) for l in pending)))
    formula_issues = [line for line in priced['lines'] if line.get('formula_issue')]
    if formula_issues:
        warnings.append(f"{_pl(len(formula_issues), 'quantity formula')} {'uses' if len(formula_issues) == 1 else 'use'} saved fallback quantities; review before bidding.")
        issue("formula_fallback", "warn", "Quantity formulas", warnings[-1])

    # ── lists: model value, else the company standard (same fallback the render uses) ──
    # The estimator's list for this bid, else the company's own inclusions (setup › Proposal), else what the price carries
    # (e2e 2026-10-31: the company's inclusions were saved and never printed; internal condition tags printed instead).
    # the estimator's list, the company's, else each carried finish by tag, product and rooms (never a bare code)
    # an item priced here and left out as by others on another condition names where it is included (Michael 2026-12-18)
    _names = {c["scope_item_ref"]: c["client_name"] for c in conditions}
    split = split_names(priced["lines"], _names, scope_tags)
    where = {c["scope_item_ref"]: c.get("areas") or c["tag"] or "" for c in conditions}
    inclusions = list(getattr(model, "inclusions", []) or []) or list(settings.get("standard_inclusions") or []) or [
        c["scope_text"] + (f" at {c['tag']}" if c["tag"] and not c.get("areas") and c["client_name"].lower() in split else "")
        for c in conditions if c["carried"] and c["scope_text"]]
    # a saved line keeps no review note (Fill from the scope before R8 wrote "LVT Adhesive — not named in reviewed …")
    inclusions = [client_words(x) or str(x) for x in inclusions]
    # one line per thing included: two conditions that read the same ("GWB Gypsum board") print once
    seen: set[str] = set()
    inclusions = [x for x in inclusions if (k := str(x).strip().lower()) not in seen and not seen.add(k)]
    # an inclusion line that names the takeoff's holding tag (Fill from the scope before 2026-11-05) never prints
    inclusions = [x for x in inclusions if not is_unassigned(str(x).split(" — ")[0]) and UNASSIGNED_LABEL not in str(x).upper()]
    # Attic stock is a DELIVERABLE, not just a quantity: the GC is being told the bidder
    # furnishes the maintenance material the spec asks for. Appended to whichever
    # inclusions list wins above so it survives an estimator-curated list, and only
    # when the takeoff actually carries the lines (a clause with nothing measured yet
    # would promise product no one priced). De-duped if it's already stated.
    attic = [r for r in (getattr(model, "attic_stock", []) or []) if float(getattr(r, "pct", 0) or 0) > 0]
    if attic and any(getattr(l, "attic_stock", False) for l in (getattr(model, "estimate_lines", []) or [])):
        what = "; ".join(f"{_g_pct(r.pct)}% of {(r.label or 'materials').lower()}" for r in attic)
        cite = next((r.source for r in attic if r.source), "")
        line = (f"Attic stock — {what} of the amount installed, furnished in original cartons "
                f"from the same production run" + (f" ({cite})" if cite else ""))
        if not any("attic stock" in str(x).lower() for x in inclusions):
            inclusions = list(inclusions) + [line]
    exclusions = list(getattr(model, "exclusions", []) or []) or list(settings.get("standard_exclusions") or [])
    exclusions += _answered_clarifications(model, exclusions)
    # lines left out of the bid as work by others print as exclusions (the client copy says what it does not carry); the
    # Internal draft also names them in its review notes, with what the estimate still holds for each
    left_out = [l for l in priced["lines"] if l.get("left_out")]
    have = {str(x).strip().lower() for x in exclusions}
    own_names = {c["scope_item_ref"]: c["client_name"] for c in conditions}
    exclusions += [x for x in left_out_exclusions(priced["lines"], own_names, scope_tags, where) if x.lower() not in have]
    # what the price leaves out is no inclusion, also on a list saved before it was left out (Fill from the scope)
    # (tester 2026-12-15: GWB and CT left out as by others still printed under Inclusions); an installation left out
    # while its material is bid keeps the material's inclusion
    head = lambda x: str(x).split(":")[0].strip().lower()
    material_in = _material_in_bid(priced["lines"])
    out_heads = {head(c["scope_text"]) for c in conditions if c["left_out"] and c["scope_text"]}
    out_heads |= {plain_name(l.get("item"), str(l.get("finish_tag") or ""), own_names.get(l.get("scope_item_ref"), ""),
                             scope_tags).lower() for l in left_out
                  if not (l.get("role") == "labor" and material_in.get(l.get("scope_item_ref")))} - {""}
    # …but an item the bid still prices on another condition stays included (its exclusion names the other scope): a client
    # copy never lists as excluded what it charges for (Michael 2026-12-18)
    out_heads -= split
    out_whole = {str(c["scope_text"]).strip().lower() for c in conditions if c["left_out"] and c["scope_text"]}
    inclusions = [x for x in inclusions if head(x) not in out_heads and str(x).strip().lower() not in out_whole]
    if left_out:
        names = list(dict.fromkeys(_tag_and_name(l, own_names, scope_tags, ": ") for l in left_out))
        warnings.append(f"{_pl(len(names), 'line')} left out of the bid as work by others (no price, listed under Exclusions): "
                        + "; ".join(names) + ". Put them back from the readiness check, or price them on the estimate.")
    warranty = (record.get("warranty_override") or "").strip() or (settings.get("warranty_text") or "").strip()

    # ── bid alternates: priced separately, never in the Bid Total (alternates.py) ──
    # One line per alternate the takeoff actually assigns something to, in the GC's own
    # numbering and wording. An alternate with nothing in it would print as "ADD $0.00" —
    # a number the GC could hold us to — so it stays off the page and the notes say why.
    alternates = []
    for a in (priced.get("alternates") or []):
        if not a.get("lines"):
            warnings.append(f"{a['label']}: nothing is assigned to this alternate yet — left off the proposal.")
            continue
        if a.get("unpriced") and not a.get("total"):
            # every line still unrated: "ADD $0.00" would be a number the GC could hold us to
            warnings.append(f"{a['label']}: {a['unpriced']} line(s) have no price yet — left off the proposal until they do.")
            continue
        if a.get("unpriced"):
            warnings.append(f"{a['label']}: {a['unpriced']} line(s) in this alternate have no price and are not in its amount.")
        if not a.get("registered"):
            warnings.append(f"{a['label']}: named on the takeoff but not in the Alternates list.")
        alternates.append({"label": a["label"], "description": a.get("description") or "",
                           "sign": a["sign"], "total": a["total"]})
    alt_notes = [w for w in warnings if any(w.startswith(f"{a['label']}:") for a in (priced.get("alternates") or []))]
    if alt_notes:
        issue("alternates", "warn", "Alternates", " ".join(alt_notes))

    # The tax line states its rate (breakdown). A rate that is not the company's own is shown for review before it goes
    # out (2026-11-05: "Sales tax (1.57% of materials)" printed; the pricing fix is separate).
    company_tax = settings.get("default_tax_rate_pct")
    bid_tax = totals.get("tax_rate_pct")
    if (isinstance(company_tax, (int, float)) and isinstance(bid_tax, (int, float)) and company_tax > 0 and bid_tax > 0
            and abs(float(company_tax) - float(bid_tax)) > 1e-6 and totals.get("tax")):
        issue("tax_rate", "warn", "Sales tax rate",
              f"This bid carries sales tax at {_g_pct(bid_tax)}%; the company rate is {_g_pct(company_tax)}%. "
              "Confirm the job's rate before sending.")
    days = int(float(settings.get("proposal_valid_days", 30) or 30))
    expiration, before_due = proposal_expiration(record, days)
    if before_due:
        issue("expiration_before_due", "warn", "Proposal expires before the bid is due",
              f"The proposal expires {expiration}, before the bid is due ({str(record.get('bid_due_date'))[:10]}): "
              "the offer would lapse before the GC opens it. Set a later date.", "bid")
        warnings.append(issues[-1]["detail"])

    # Qualifications: the basis carried for every RFI still open — "absent a timely
    # response we carry X" is exactly the assumption a GC needs to read next to the price.
    from modules.estimator_guide.model import person_rfis
    qualifications = []
    for r in person_rfis(model):
        st = getattr(r, "status", "")
        st = st.value if hasattr(st, "value") else str(st or "")
        alt = (getattr(r, "alternative", "") or "").strip()
        if alt and st != "resolved":
            title = (getattr(r, "title", "") or "").strip()
            qualifications.append(f"{title}: {alt}" if title else alt)

    # ── who it is addressed TO, and who is SENDING it ──
    # A real "To:" block — company, the person, address, phone, email: a proposal that
    # carries only a company name is one the GC's assistant has to chase. All five ride the project record (POST /project-info).
    gc = {"name": (record.get("gc") or "").strip(),
          "attn": (record.get("gc_attn") or "").strip(),
          "address": (record.get("gc_address") or "").strip(),
          "email": (record.get("gc_email") or "").strip(),
          "phone": (record.get("gc_phone") or "").strip()}
    # The estimator SENDING the bid signs it. The one who took the job off is not always
    # the one who sends it, so it is the project's own field — falling back to the company representative (the settings
    # value every bid used to print) rather than to nobody.
    submitter = (record.get("estimator") or "").strip() or (settings.get("company_contact") or "").strip()

    from project_scope import suite_packages, trade_label_for, trades_in_words
    flooring_project = bool(suite_packages(record, "flooring"))
    # the trades of the scope being bid (a blank trade is flooring on a flooring job), else the project's / company's trades
    # (each from the current estimate lines: a condition with none is not bid, item 19)
    on_estimate = [c for c in conditions if c["in_estimate"]]
    # …less what the price leaves out whole: every line left out as work by others is on the Exclusions list, so the scope
    # sentence, the trades and Materials & Quantities (template_fields) never name it too (retest 2026-12-16, item 2)
    in_scope = [c for c in on_estimate if not c["dropped"]]
    bid_trades = lead_trades([c["bid_trade"] for c in in_scope], settings)
    # "general" is a catch-all package, not a trade a GC reads: "Furnish and install the General, Drywall & framing …"
    # (test 2026-11-21 ISSUE-19). project_scope.trade_label_for already leaves it out.
    trade_label = (trades_in_words(bid_trades) if bid_trades
                   else trade_label_for(record, (settings or {}).get("trades_in_scope") or []))
    project_info = {
        "name": record.get("name") or getattr(model, "project_name", "") or model.project_id,
        # the jobsite: the project's own address, never the title block's (the AI parse's title-block address was the
        # architect's office, "3765 S Higuera St, Suite 102", printed as the jobsite: tester 2026-12-15)
        "address": (record.get("address") or "").strip(),
        "owner": (record.get("building_owner") or "").strip(),
        "architect": (record.get("architect") or (getattr(pm, "architect", "") if pm else "")).strip(),
        "plan_date": (record.get("plan_date") or (getattr(pm, "plan_date", "") if pm else "")).strip(),
        "bid_due_date": (record.get("bid_due_date") or "").strip(),
    }
    # A header field the project leaves empty prints what the plans' title block states (e2e 2026-10-31: the jobsite
    # address was read off the cover sheet, and the proposal printed "—"). Only a sure read prints (the project's own
    # label or project block): a bare ADDRESS on a cover is as often the architect's office, and a client copy printed
    # one as the jobsite (TTV walk 2026-12-10). `from_plans` names them, so the estimator sees where each came from.
    from_plans = {}
    plans = _plans_found(model, record) if any(not project_info[k] for k in _PLANS_FIELDS.values()) else {}
    for field, key in _PLANS_FIELDS.items():
        hit = plans.get(field) or {}
        if not project_info[key] and hit.get("value") and hit.get("strong"):
            project_info[key] = str(hit["value"]).strip()
            from_plans[key] = {"value": project_info[key], "sheet": hit.get("sheet") or ""}
    project_info["from_plans"] = from_plans
    # an address the plans print as an office's (the architect's, an engineer's) is no jobsite, however it got onto the
    # project (an earlier parse copied the title block's): blank, the estimator types the jobsite
    if project_info["address"]:
        import title_block
        if title_block.is_office(project_info["address"], _plans_offices(model, record)):
            project_info["address"] = ""
            from_plans.pop("address", None)
    return {
        "currency": currency, "units_system": model.units_system,
        "generic_trades": any(si.trade for si in model.scope_items if not si.excluded),
        "company": {k: (settings.get(f"company_{k}") or "").strip()
                    for k in ("name", "contact", "address", "phone", "email", "license")},
        "gc": gc,
        "submitter": submitter,
        "project": project_info,
        # A flooring project (a Flooring work package, or a project older than packages) reads "Division 9 flooring";
        # any other trade's proposal names the company's trades instead (live 2026-10-18: every trade said flooring).
        "flooring_project": flooring_project,
        # the project's trades in words (project_scope.trade_label_for): "Division 9 flooring" only on a flooring job
        "trade_label": trade_label,
        "scope_line": _scope_line([c for c in in_scope if not c["left_out"]], trade_label, material_out, labor_out, record, settings),
        # each finish by tag, product and rooms (the letterhead proposal's Scope; Fill from the scope)
        "scope_by_tag": [c["scope_text"] + (f" — {c['allowance']}" if c["allowance"] else "") for c in in_scope
                         if c["scope_text"]],
        "added_items": added_items,
        # Materials & Quantities: the conditions on the estimate now (the gates above read every condition)
        "conditions": on_estimate,
        "labor_lines": labor_out,
        "material_lines": material_out,
        "unitemized": unitemized,
        "totals": totals,
        "alternates": alternates,
        "labor_only": bool(totals.get("labor_only")),
        "stub": placeholder,
        "placeholder_lines":placeholder_lines,
        "inclusions": inclusions,
        "exclusions": exclusions,
        # lines left out of the bid as work by others (the readiness gate shows them, with Put back): keys and names
        "left_out": {"keys": list(dict.fromkeys(l["line_key"] for l in left_out if l.get("line_key"))),
                     "items": list(dict.fromkeys(_tag_and_name(l, own_names, scope_tags) for l in left_out))},
        "warranty": warranty,
        "terms": (record.get("terms_text") or settings.get("terms_text") or "").strip(),
        "addenda": list(record.get("addenda") or []),
        # "Addenda 1–3 acknowledged and included." — acknowledged AND priced records only (revisions plan 3.3)
        "addenda_included": _addenda_included(record),
        "expiration": expiration,
        "valid_days": days,
        "client_markups": "itemized" if settings.get("proposal_client_markups") == "itemized" else "rolled",
        "qualifications": qualifications,
        "issued": date.today().isoformat(),
        "warnings": warnings,
        "issues": issues,
        "record_layout": record.get("proposal_layout") if isinstance(record.get("proposal_layout"), dict) else None,
        # client = the GC-ready document; internal = a watermarked "Internal draft" that carries the review notes.
        # A context with a blocking issue is never a client document (see with_gate / for_send_override).
        "mode": "internal" if any(i["severity"] == "block" for i in issues) else "client",
        **({'incomplete': True} if needs_qty or unpriced or pending or formula_issues
           or any(line.get('price_tbd') for line in priced['lines'])
           or any(alt.get('unpriced') for alt in priced.get('alternates', [])) else {}),
    }



# ── template rendering ────────────────────────────────────────────────────────

# ── what the client document prints: the breakdown rows and the itemized sections ─────────────────────────────────
# Every figure on the client proposal can be checked from what is printed (e2e round 2, 2026-10-31):
# * a markup row (overhead, contingency, profit, bond, other markups) prints its amount, never a percent (MARKUP_PERCENTS
#   below: overhead's base is the company's cost, which is never printed, so no markup states a rate a GC could not
#   check). Sales tax names its percent and what it is a percent of, only when that percent of the printed figures IS
#   its amount, to the cent: "Sales tax (6.5% of materials)".
# * the itemized lines are grouped by cost category (Labor, Materials, Equipment, Subcontracts, Other), each section
#   adding up to its breakdown row.
# * money prints with two decimals (four below $1). By default a line prints its quantity and amount (lump sum per
#   line); with "Itemized with unit prices" the unit price prints rounded to the cent, the amount is quantity × that
#   printed price, and the cents the rounding moves are one visible "Rounding of unit prices" line in the section, so
#   the section, the breakdown and the bid total do not change.
_CATEGORY_ORDER = (("labor", "Labor"), ("material", "Materials"), ("equipment", "Equipment"), ("subcontract", "Subcontracts"),
             ("other", "Other"), ("travel", "Travel & lodging"), ("installed", "Installed work"))
_SECTION_LABEL = dict(_CATEGORY_ORDER)
UNIT_ROUNDING_LABEL = "Rounding of unit prices"

# MARKUP_PERCENTS (e2e round 3): "Overhead $2,610.32" printed beside "Profit (5%)" and "Sales tax (6% of materials)" —
# one markup with a rate, one without. Overhead (and contingency) are a percent of the company's DIRECT COST, which the
# client document never prints (it would hand the GC the margin), so their percent can never be checked from the page.
# Rather than mix checkable and uncheckable rates, NO markup line prints a percent: overhead, contingency, profit, bond
# and any other markup print their dollar amounts, and every printed row adds up to the bid to the cent. Sales tax is not
# a markup — it is a statutory rate on the printed Materials (or the rows it names) — so it keeps its rate and its base,
# and that percent checks to the cent (_labelled prints it only when it does).
MARKUP_PERCENTS = False
# Markup steps the client document names in its own words; any other (a company's own sell step) is "Other markups".
_CLIENT_STEP = {"overhead": "Overhead", "contingency": "Contingency", "profit": "Profit", "bond": "Bond", "tax": "Sales tax"}


def _row(label, amount, section=None, pct=None, check=None, base=None, cats=(), step=None):
    """One breakdown row. `check` is how its percent can be verified from the page: "above" (the rows printed above
    it), "cats" (its categories' rows), "base" (a stated sell-level base), or None (no percent prints)."""
    return {"name": label, "label": label, "amount": amount, "section": section, "pct": pct, "check": check,
            "base": base, "cats": tuple(cats or ()), "delta": 0.0, "step": step}


def _section_of(line: dict, stack: bool) -> str:
    """The itemized section a sell-level line prints in: its cost category (stack engine); labor or materials (the
    legacy engine prices every non-labor line as material); installed prices their own."""
    if line.get("matched_by") == "installed":
        return "installed"
    labor = line.get("role") == "labor"
    if not stack:
        return "labor" if labor else "material"
    category = line.get("cost_category") or ("labor" if labor else "material")
    return category if category in _SECTION_LABEL else "other"


def _installed_rows(t: dict) -> list[dict]:
    """The installed work (pricing.py's installed method) and its own tax, when the bid carries any."""
    if not t.get("installed_bid"):
        return []
    rows = [_row("Installed work (labor and material)", t["installed_bid"], "installed")]
    if t.get("installed_tax"):
        rows.append(_row("Sales tax", t["installed_tax"], pct=float(t.get("installed_tax_pct") or 0), check="cats",
                         cats=("installed",)))
    return rows


def _raw_rows(t: dict) -> list[dict]:
    """Labor / materials / … / tax, then whichever markups this bid carries, before the cents are reconciled. A markup
    at 0 is left off — a "Bond $0.00" line reads as a question to the GC."""
    rows: list[dict] = []
    if t.get("pricing_engine") == "stack":
        rows = [_row(_SECTION_LABEL.get(cat, "Other"), value, cat if cat in _SECTION_LABEL else "other")
                for cat, value in t["category_bids"].items() if value]
        rows += _installed_rows(t)
        other = None   # the company's own steps, as one row where the first of them falls
        for step in t["markup_steps"]:
            if step["kind"] not in ("sell", "tax") or not (step["amount"] or step.get("rate_pct") and step["kind"] == "tax"):
                continue
            if step.get("basis") == "cost_marked_up":
                continue   # a tax carried in the marked-up price is inside the category rows already

            # the GC reads what a markup is, never the company's own name for it (e2e 2026-10-31)
            name = _CLIENT_STEP.get(step.get("id")) or ("Sales tax" if step["kind"] == "tax" else None)
            if step["kind"] == "tax" and "tax" in str(step.get("name") or "").lower():
                name = " ".join(str(step["name"]).split())[:60]      # "Kentucky sales tax", as the company named it
            if not name:
                if other is None:
                    other = _row("Other markups", 0.0)
                    rows.append(other)
                other["amount"] = round(other["amount"] + step["amount"], 2)
                continue
            cats = step.get("categories") or ()
            if step["kind"] == "tax":   # a tax names its rate and the printed rows it is taken of
                rows.append(_row(name, step["amount"], pct=step.get("rate_pct", 0), check="cats", base=step.get("base"), cats=cats,
                                 step=step.get("id")))
                rows[-1]["basis"] = step.get("basis") or "sell"
            else:                       # a markup prints its amount (MARKUP_PERCENTS)
                rows.append(_row(name, step["amount"], step=step.get("id")))
        rows = [r for r in rows if r is not other or r["amount"]]
    else:
        # Materials carry their handling (a cost step) inside them: the GC is never shown the company's internal markup
        # names (e2e 2026-10-31: "Materials (incl. 2% materials handling)" printed on the client proposal).
        rows = [_row("Labor", t["labor_bid"], "labor"), _row("Materials", t["hard_material_bid"], "material")]
        if t.get("installed_bid"):
            # an installed-priced bid shows its installed work; labor and materials only where something is priced apart
            rows = [r for r in rows if r["amount"]] + _installed_rows(t)
        if t.get("travel_cost"):
            rows.append(_row("Travel & lodging", t["travel_cost"], "travel"))
        if float(t.get("tax_rate_pct") or 0) and not t.get("tax_in_cost") and (t.get("tax") or not t.get("installed_bid")):
            rows.append(_row("Sales tax", t["tax"], pct=float(t["tax_rate_pct"]), check="cats", base=t.get("hard_material_bid"), step="tax",
                             cats=("material",)))
        # every markup prints its amount alone (MARKUP_PERCENTS)
        for key, label in (("overhead", "Overhead"), ("contingency", "Contingency"), ("profit", "Profit"), ("bond", "Bond")):
            if t.get(key):
                rows.append(_row(label, t[key], step=key))
        other = sum(step["amount"] for step in t.get("markup_steps", [])
                    if step["kind"] == "sell" and step["id"] not in ("overhead", "contingency", "profit", "bond") and step["amount"])
        if other:
            rows.append(_row("Other markups", round(other, 2)))
    if t.get("rounding_adj"):
        rows.append(_row("Rounding", t["rounding_adj"]))
    return rows


def _pct_ok(rows: list[dict], i: int, how: str) -> bool:
    """Does the row's percent of the printed figure (`how`) give its printed amount, to the cent?"""
    r = rows[i]
    if r["pct"] is None:
        return False
    if how == "above":
        base = sum(x["amount"] for x in rows[:i])
    elif how == "cats":
        mine = [x["amount"] for x in rows if x["section"] and x["section"] in r["cats"]]
        if not mine:
            return False
        base = sum(mine)
    else:
        if not isinstance(r["base"], (int, float)):
            return False
        base = r["base"]
    return _half_up(float(r["pct"]) / 100 * _half_up(base, 2), 2) == _half_up(r["amount"], 2)


def _checks(rows: list[dict], i: int) -> list[str]:
    r = rows[i]
    if not r["check"]:
        return []
    # a stated base is the fallback of a sell-level step (tax, a "sell" or "total" step), never of a cost-based one
    return [r["check"], "base"] if r["check"] != "base" else ["base"]


def _passing(rows: list[dict]) -> set:
    return {i for i in range(len(rows)) if any(_pct_ok(rows, i, how) for how in _checks(rows, i))}


def _reconcile(rows: list[dict], bid_total: float) -> list[dict]:
    """Totals saved before per-line pricing only (breakdown): make the printed rows add up to the bid. Each row is a rounded share of an unrounded total, so they can miss it
    by up to half a cent each: the cents go one per row, first to a row that states no percent and is not itemized,
    then to a percent row whose percent still checks, then to an itemized section (whose largest line takes it). A
    cent never breaks a percent that checked. A gap bigger than rounding can explain is NOT hidden inside a row — it
    is logged and shown on its own line, so nobody reads it as labor or material."""
    rows = [dict(r) for r in rows]
    if not rows:
        return rows
    cents = round((bid_total - sum(r["amount"] for r in rows)) * 100)
    if not cents:
        return rows
    if abs(cents) > len(rows):
        log.warning("proposal breakdown misses the bid total by %.2f; shown as its own row", cents / 100)
        return rows + [_row("Adjustment", round(cents / 100, 2))]
    step = 0.01 if cents > 0 else -0.01

    def rank(i):
        r = rows[i]
        return (2 if r["section"] else 1 if r["pct"] is not None else 0, -abs(r["amount"]))
    order = sorted(range(len(rows)), key=rank)
    used: set = set()
    for _ in range(abs(cents)):
        before = _passing(rows)
        pick = None
        for i in order:
            if i in used:
                continue
            kept = rows[i]["amount"]
            rows[i]["amount"] = round(kept + step, 2)
            if before <= _passing(rows):
                pick = i
                break
            rows[i]["amount"] = kept
        if pick is None:
            pick = next(i for i in order if i not in used) if len(used) < len(rows) else order[0]
            rows[pick]["amount"] = round(rows[pick]["amount"] + step, 2)
        rows[pick]["delta"] = round(rows[pick]["delta"] + step, 2)
        used.add(pick)
    return rows


def _labelled(rows: list[dict], currency="USD") -> list[dict]:
    """Each row's printed label: its percent and what it is a percent of, where that checks to the cent. A sales tax
    always states its rate and basis (the estimator's proposals do: "Kentucky sales tax (6% on materials)"): one taken
    of material COST, which the page never prints, says so instead of a percent of the printed figure."""
    present = [x["section"] for x in rows if x["section"]]
    for i, r in enumerate(rows):
        r["label"] = r["name"]
        if r.get("pct") and "tax" in str(r["name"]).lower() and r.get("basis") == "cost":
            mine = [s for s in present if s in r["cats"]] or list(r["cats"])
            words = trades_words([_SECTION_LABEL.get(s, s).lower().rstrip("s") if s == "material" else _SECTION_LABEL.get(s, s).lower()
                                  for s in mine]) or "materials"
            r["label"] = f"{r['name']} ({_g_pct(r['pct'])}% on {words} cost)"
            continue
        for how in _checks(rows, i):
            if not _pct_ok(rows, i, how):
                continue
            pct = _g_pct(r["pct"])
            if how == "above":
                r["label"] = f"{r['name']} ({pct}%)"
            elif how == "cats":
                mine = [s for s in present if s in r["cats"]]
                words = ("the work" if len(mine) > 1 and set(mine) == set(present)
                         else trades_words([_SECTION_LABEL[s].lower() for s in mine]))
                r["label"] = f"{r['name']} ({pct}% of {words})"
            else:
                r["label"] = f"{r['name']} ({pct}% of {_money(r['base'], currency)})"
            break
    return rows


def trades_words(words: list[str]) -> str:
    """["labor", "materials", "equipment"] -> "labor, materials and equipment"."""
    words = [w for w in words if w]
    return words[0] if len(words) == 1 else ", ".join(words[:-1]) + " and " + words[-1] if words else ""


def breakdown(t: dict, currency="USD") -> list[dict]:
    """The printed breakdown rows, labelled: [{label, amount, section, delta, …}]. Totals figured line by line
    (per_line) add up to the bid as they stand — each row is a sum of printed figures — so no cent is moved; a gap
    would be a pricing bug, logged and printed on its own row, never hidden. Totals saved before per-line pricing
    (a bid sent earlier) keep the cent reconciliation they were sent with (_reconcile)."""
    rows = _raw_rows(t)
    if not per_line(t):
        return _labelled(_reconcile(rows, t["bid_total"]), currency)
    gap = round(t["bid_total"] * 100) - sum(round(r["amount"] * 100) for r in rows)
    if gap:
        log.warning("proposal breakdown misses the bid total by %.2f; shown as its own row", gap / 100)
        rows = rows + [_row("Adjustment", round(gap / 100, 2))]
    return _labelled(rows, currency)


_MARKUP_STEPS = ("overhead", "contingency", "profit", "bond")


def _is_markup_row(r: dict) -> bool:
    return not r.get("section") and (r.get("step") in _MARKUP_STEPS or r.get("name") == "Other markups")


def _shares(total_cents: int, weights: list[float]) -> list[int]:
    """`total_cents` split in proportion to `weights`, whole cents that add up exactly (largest remainder)."""
    w = [max(float(x), 0.0) for x in weights]
    whole = sum(w)
    if not whole:
        return [0] * len(w)
    raw = [total_cents * x / whole for x in w]
    out = [int(v // 1) if total_cents >= 0 else -int((-v) // 1) for v in raw]
    left = total_cents - sum(out)
    step = 1 if left > 0 else -1
    for i in sorted(range(len(w)), key=lambda i: -abs(raw[i] - out[i]))[:abs(left)]:
        out[i] += step
    return out


def roll_markups(rows: list[dict]) -> list[dict]:
    """The client proposal's breakdown with overhead, contingency, profit, bond and other markups carried inside the
    rows of priced work (live test #64: the client PDF itemized Overhead and Profit), in proportion to each row, to the
    cent: the rows still add up to the bid total. Each work row's `delta` takes its share, so its itemized section's lines
    carry it too (_section_lines). A sales tax keeps its rate (the base it was taken of is no longer printed apart). The
    rows as they were when there is no work row to carry them."""
    rows = [dict(r) for r in rows]
    marks = [r for r in rows if _is_markup_row(r)]
    work = [r for r in rows if r.get("section") and r["amount"] > 0]
    if not marks or not work:
        return rows
    cents = sum(round(r["amount"] * 100) for r in marks)
    for r, c in zip(work, _shares(cents, [r["amount"] for r in work])):
        r["amount"] = round(r["amount"] + c / 100, 2)
        r["delta"] = round(r.get("delta", 0.0) + c / 100, 2)
    out = [r for r in rows if not _is_markup_row(r)]
    for r in out:
        if r.get("pct") and "tax" in str(r["name"]).lower() and r["label"] != r["name"]:
            r["label"] = f"{r['name']} ({_g_pct(r['pct'])}%)"
    return out


def client_rows(ctx: dict, currency="USD") -> list[dict]:
    """The breakdown rows a proposal prints: a client copy rolls its markups into the work (unless the company chose
    to itemize them, settings proposal_client_markups); an Internal draft itemizes every one."""
    rows = breakdown(ctx["totals"], currency)
    if ctx.get("mode") == "client" and ctx.get("client_markups", "rolled") == "rolled":
        return roll_markups(rows)
    return rows


def printed_breakdown(t: dict | None, currency="USD") -> list[dict]:
    """The breakdown rows exactly as the client document prints them — [{label, amount, section}] — for the screens that
    show the same figures (the markup drawer's "sells for", frontend lib/estimateGrid.js reconcileEstimate). ONE rounding
    rule: the backend rounds and reconciles the cents once (breakdown), and every screen shows these figures, so the
    drawer, the proposal preview and the PDF never differ by a penny (e2e round 3). [] when there is nothing priced."""
    if not isinstance(t, dict) or t.get("bid_total") is None:
        return []
    try:
        return [{"label": r["label"], "amount": r["amount"], "section": r["section"], "step": r.get("step")}
                for r in breakdown(t, currency)]
    except (KeyError, TypeError, ValueError):   # totals without the fields a breakdown needs (an old saved bid)
        log.debug("printed breakdown unavailable", exc_info=True)
        return []


def _breakdown_rows(t: dict, currency="USD") -> list[tuple[str, object]]:
    """[(label, amount)] as the client document prints them; they add up to the bid total to the cent."""
    return [(r["label"], r["amount"]) for r in breakdown(t, currency)]


def _signed(value: float, currency="USD") -> str:
    """A rounding amount with its sign in front: +$1.72, −$6.48 (a real minus)."""
    from display_format import MINUS
    return (MINUS if value < 0 else "+") + _money(abs(value), currency)


def _unit_round(value: float) -> float:
    """A printed unit price: to the cent from $1 up, four decimals below a dollar."""
    return _half_up(value, 2 if abs(value) >= 1 else 4)


def _unit_text(value: float, currency="USD") -> str:
    """A unit price with the decimals it needs, 2 to 4: $2.70, $1.5714, $0.0712 (never more than four)."""
    places = next((k for k in (2, 3) if abs(round(value, k) - value) < 1e-9), 4)
    return _money(value, currency) if places == 2 else _unit_money(value, places, currency)


def _unit_for(qty: float, amount: float) -> float:
    """The unit price to print beside a quantity and its amount: the fewest decimals (2 to 4) at which the printed quantity
    times the printed price, to the cent, is the printed amount; four when none does (the rest is the section's one
    "Rounding of unit prices" row). A reader multiplying what is printed lands on the amount, or within that row."""
    exact = amount / qty
    for places in (2, 3, 4):
        unit = _half_up(exact, places)
        if _half_up(qty * unit, 2) == _half_up(amount, 2):
            return unit
    return _half_up(exact, 4)


def _section_lines(lines: list[dict], delta: float, *, precise=False, unit_prices=False) -> tuple[list[dict], float]:
    """The printed rows of one itemized section and its "Rounding of unit prices" amount (0 when none). `delta` is the
    cent(s) the breakdown reconciliation gave this section's row: it lands on the largest line (or in the rounding
    line with unit prices), so the section still adds up to its row."""
    out = []
    # a share bigger than the cents a reconciliation moves (the client copy's markups, roll_markups) is carried by every
    # priced line in proportion to it, before any unit price is figured; a cent still lands on the largest line
    exts = [ln.get("extended") if isinstance(ln.get("extended"), (int, float)) else None for ln in lines]
    priced_n = sum(1 for x in exts if x is not None)
    carry = {}
    if priced_n and abs(round(delta * 100)) > priced_n:
        idx = [i for i, x in enumerate(exts) if x is not None]
        carry = dict(zip(idx, _shares(round(delta * 100), [exts[i] for i in idx])))
        lines = [({**ln, "extended": round(ln["extended"] + carry[i] / 100, 2)} if i in carry else ln) for i, ln in enumerate(lines)]
        delta = 0.0
    from markup import qty_places, typed_places
    for ln in lines:
        ext = ln.get("extended")
        qty = ln.get("qty")
        row = {"item": ln.get("item"), "tag": ln.get("finish_tag") or ln.get("code") or "", "unit": ln.get("unit") or "",
               "qty": qty, "places": qty_places(ln), "amount": ext, "unit_price": None, "flag": bool(ln.get("price_tbd")),
               "waste": ""}
        if isinstance(ln.get("net_qty"), (int, float)) and ln.get("waste_pct"):
            # what the quantity was bought for: the measured quantity and the waste on it (build_context)
            net_places = typed_places(ln["net_qty"]) if ln.get("base_qty_typed") else None   # a typed net (owner E2)
            row["waste"] = f"{_qty(ln['net_qty'], precise, places=net_places)} {row['unit']} measured + {_g_pct(round(ln['waste_pct'] * 100, 2))}% waste".replace("  ", " ")
        if unit_prices and isinstance(ext, (int, float)) and isinstance(qty, (int, float)):
            q = _half_up(qty, row["places"])   # the quantity as printed (_qty) and as priced
            if q:
                unit = _unit_for(q, _half_up(ext, 2))
                row.update(qty=q, unit_price=unit, amount=_half_up(q * unit, 2))
        out.append(row)
    priced = [r for r in out if isinstance(r["amount"], (int, float))]
    target = round(sum(ln["extended"] for ln in lines if isinstance(ln.get("extended"), (int, float))) + delta, 2)
    if not unit_prices:
        if delta and priced:
            largest = max(priced, key=lambda r: abs(r["amount"]))
            largest["amount"] = round(largest["amount"] + delta, 2)
        return out, 0.0
    return out, round(target - sum(r["amount"] for r in priced), 2)


def _section_block(label: str, lines: list[dict], delta: float, currency="USD", *, precise=False, unit_prices=False,
                   heading=True, tag_column=True) -> tuple[str, str]:
    """One itemized section as (html, text): its heading, then a table that leaves out a column with nothing in it.
    `tag_column`: False on the client copy (a condition's tag is the takeoff's word, never the client's)."""
    from library_render import e
    rows, rounding = _section_lines(lines, delta, precise=precise, unit_prices=unit_prices)
    tags = tag_column and any(r["tag"] for r in rows)
    units = unit_prices and any(r["unit_price"] is not None for r in rows)
    head = ("<tr><th>Item</th>" + ("<th>Tag</th>" if tags else "") + '<th class="num">Qty</th><th>Unit</th>'
            + ('<th class="num">Unit price</th>' if units else "") + '<th class="num">Amount</th></tr>')
    body = ""
    for r in rows:
        flag = ' <span class="flag">TBD — selection pending</span>' if r["flag"] else ""
        unit = (_unit_text(r["unit_price"], currency) if r["unit_price"] is not None else "") if units else None
        waste = f'<div class="qty-note" style="color:#555;font-size:8.5pt;">{e(r["waste"])}</div>' if r["waste"] else ""
        body += (f'<tr><td>{e(r["item"])}{flag}{waste}</td>' + (f'<td>{e(r["tag"])}</td>' if tags else "")
                 + f'<td class="num">{_qty(r["qty"], precise, r["unit"], r["places"])}</td><td>{e(r["unit"])}</td>'
                 + (f'<td class="num">{unit}</td>' if units else "")
                 + f'<td class="num">{_money(r["amount"], currency)}</td></tr>')
    if rounding:
        span = 3 + (1 if tags else 0) + (1 if units else 0)
        body += (f'<tr class="rounding"><td colspan="{span}">{UNIT_ROUNDING_LABEL} (unit prices are shown to at most four decimals)</td>'
                 f'<td class="num">{_signed(rounding, currency)}</td></tr>')
    html = (f"<h2>{e(label)}</h2>" if heading else "") + f"<table><thead>{head}</thead><tbody>{body}</tbody></table>"
    text = "\n".join([label] * heading + [
        f"- {r['item']} — {_qty(r['qty'], precise, r['unit'], r['places'])} {r['unit']}" + (f" ({r['waste']})" if r["waste"] else "")
        + (f" @ {_unit_text(r['unit_price'], currency)}" if units and r["unit_price"] is not None else "")
        + f" — {_money(r['amount'], currency)}" for r in rows]
        + ([f"- {UNIT_ROUNDING_LABEL} — {_signed(rounding, currency)}"] if rounding else []))
    return html, text


def itemized_sections(ctx: dict, rows: list[dict] | None = None, *, unit_prices=False) -> list[dict]:
    """The itemized page's sections in cost-category order: [{key, label, lines, delta}]. Each section's lines (plus the
    cents its breakdown row took) add up to that row, less any untagged scope the notes disclose."""
    t = ctx["totals"]
    stack = t.get("pricing_engine") == "stack"
    rows = rows if rows is not None else client_rows(ctx, ctx.get("currency") or "USD")
    delta = {r["section"]: r["delta"] for r in rows if r.get("section")}
    by: dict[str, list[dict]] = {}
    # a line without a role (a hand-built preview context) belongs to the list it came in
    for role, lines in (("labor", ctx["labor_lines"]), ("finish", ctx["material_lines"])):
        for ln in lines:
            by.setdefault(_section_of({"role": role, **ln}, stack), []).append(ln)
    return [{"key": key, "label": label, "lines": by[key], "delta": delta.get(key, 0.0)}
            for key, label in _CATEGORY_ORDER if by.get(key)]


def _itemized_block(ctx: dict, rows: list[dict], *, unit_prices=False, keys=None, untitled=()):
    from library_render import Block
    currency = ctx.get("currency") or "USD"
    precise = bool(ctx.get("generic_trades") or ctx.get("units_system") == "metric")
    html, text = [], []
    for s in itemized_sections(ctx, rows, unit_prices=unit_prices):
        if keys is not None and s["key"] not in keys:
            continue
        h, tx = _section_block(s["label"], s["lines"], s["delta"], currency, precise=precise, unit_prices=unit_prices,
                               heading=s["key"] not in untitled, tag_column=ctx.get("mode") == "internal")
        html.append(h)
        text.append(tx)
    return Block("".join(html), "\n\n".join(text))


def _money_table(rows: list[tuple[str, object]], total: tuple[str, object] | None, currency="USD"):
    from library_render import Block, e
    body = "".join(f'<tr><td>{e(k)}</td><td class="num">{_money(v, currency)}</td></tr>' for k, v in rows)
    if total:
        body += f'<tr class="total-row"><td>{e(total[0])}</td><td class="num">{_money(total[1], currency)}</td></tr>'
    text = "\n".join(f"{k}: {_money(v, currency)}" for k, v in rows + ([total] if total else []))
    return Block(f'<table style="max-width:440px;">{body}</table>', text)


def template_fields(ctx: dict, logo_uri: str = "", doc_title: str = "Bid Submittal Form", *, unit_prices: bool = False) -> dict:
    """Every proposal merge field (library_render.PROPOSAL_FIELDS) from a built context. `unit_prices`: the itemized
    lines print unit prices (the "Itemized with unit prices" detail level); otherwise each line prints its quantity and
    amount."""
    currency = ctx.get("currency") or "USD"
    money = lambda value: _money(value, currency)
    from library_render import Block, PAGE_BREAK, e, kv_block, letterhead_block, list_block, signature_block
    t, p, gc, co = ctx["totals"], ctx["project"], ctx["gc"], ctx["company"]
    company_name = co.get("name") or _tt.COMPANY
    submitter = ctx.get("submitter") or ""
    alts = ctx.get("alternates") or []

    # To / From blocks. A blank contact line is left OUT rather than printed empty — an
    # "Attn:" with nothing after it reads as a field somebody forgot.
    gc_contact = " · ".join(x for x in (gc.get("phone"), gc.get("email")) if x)
    co_contact = " · ".join(x for x in (co.get("phone"), co.get("email")) if x)
    to_html = (f'<div class="block"><div class="label">Bid requestor</div>'
               f'<div style="font-weight:600;">{e(gc.get("name")) or "—"}</div>'
               + (f'<div>Attn: {e(gc["attn"])}</div>' if gc.get("attn") else "")
               + (f'<div>{e(gc["address"])}</div>' if gc.get("address") else "")
               + (f"<div>{e(gc_contact)}</div>" if gc_contact else "") + "</div>")
    from_html = (f'<div class="block"><div class="label">Subcontractor</div>'
                 f'<div style="font-weight:600;">{e(company_name)}</div>'
                 + (f"<div>{e(submitter)}</div>" if submitter else "")
                 + (f'<div>{e(co.get("address"))}</div>' if co.get("address") else "")
                 + (f"<div>{e(co_contact)}</div>" if co_contact else "") + "</div>")
    client_text = "\n".join(x for x in (f"To: {gc.get('name')}" if gc.get("name") else "",
                                          f"Attn: {gc['attn']}" if gc.get("attn") else "",
                                          gc.get("address"), gc_contact) if x)
    client_block = Block(f'<div class="cols">{to_html}{from_html}</div>', client_text)

    # one term for the bid, page one and the end of the document (e2e round 4: "Bid Amount" vs "Bid Total")
    bid_label = "Base Bid Total (excludes alternates)" if alts else "Bid Total"
    rows = client_rows(ctx, currency)   # a client copy carries its markups inside the work (roll_markups)
    printed_rows = [(r["label"], r["amount"]) for r in rows]
    cost_breakdown = _money_table(printed_rows, (bid_label, t["bid_total"]), currency)
    alt_rows = "".join(
        f'<tr><td style="font-weight:600;white-space:nowrap;">{e(a["label"])}</td><td>{e(a["description"])}</td>'
        f'<td class="num">{"DEDUCT (" + money(abs(a["total"])) + ")" if a["sign"] == "deduct" else "ADD " + money(a["total"])}</td></tr>'
        for a in alts)
    alternates_table = Block(
        ('<table><thead><tr><th>Alternate</th><th>Description</th><th class="num">Amount</th>'
         f"</tr></thead><tbody>{alt_rows}</tbody></table>") if alts else "",
        "\n".join(f"{a['label']} — {a['description']}: {'DEDUCT' if a['sign'] == 'deduct' else 'ADD'} {money(abs(a['total']))}"
                  for a in alts))
    # Materials & Quantities: a column with nothing in it on any row is left out (e2e round 2: a column of "—")
    # every priced item's measured quantity: the conditions' takeoff, then the lines added in the estimate (their own
    # quantity, before waste, with their code and their name under it)
    # (a condition the price leaves out whole is named under Exclusions only: retest 2026-12-16, item 2)
    internal = ctx.get("mode") == "internal"
    # (a condition the client copy cannot name prints on the Internal draft only, by its tag: W10 c, d)
    conds = [c for c in ctx["conditions"] if not c.get("dropped") and (internal or c.get("client_name", None) != "")] + [
        {"tag": a["tag"], "name": a["item"], "type": a["type"], "product": None, "allowance": None,
         "quantities": a["quantities"]} for a in ctx.get("added_items") or []]
    show_type = any(c["type"] for c in conds)
    show_notes = any(c["product"] or c["allowance"] for c in conds)
    # the client copy names each by its item, never the takeoff's condition tag (tester 2026-12-15: CONDITION and TAG
    # columns printed "GWB", "Flex (check)"); the Internal draft keeps the tag for the estimator
    # (one name per item: the scope bullet's, c["client_name"]; an item added in the estimate by its own)
    plain = lambda c: c.get("client_name") or client_words(c.get("name") or c.get("product") or c.get("type") or "")
    cond_rows = ""
    for c in conds:
        extra = f'<div style="color:#555;font-size:8.5pt;">{e(c["allowance"])}</div>' if c["allowance"] else ""
        name = (f'<div style="font-weight:400;white-space:normal;">{e(c["name"])}</div>' if c.get("name") and c["tag"]
                else e(c.get("name") or ""))
        first = (f'<td style="font-weight:600;white-space:nowrap;">{e(c["tag"])}{name}</td>' if internal
                 else f'<td style="white-space:normal;">{e(plain(c))}</td>')
        cond_rows += ("<tr>" + first
                      + (f'<td>{e(c["type"])}</td>' if show_type else "")
                      + (f'<td>{e(c["product"] or "")}{extra}</td>' if show_notes else "")
                      + f'<td class="num">{e(c["quantities"])}</td></tr>')
    materials_table = Block(
        ('<table><thead><tr><th>' + ("Condition" if internal else "Item") + '</th>' + ("<th>Type</th>" if show_type else "")
         + ("<th>Product / Notes</th>" if show_notes else "")
         + f'<th class="num">Measured quantities (before waste)</th></tr></thead><tbody>{cond_rows}</tbody></table>') if cond_rows else "",
        "\n".join(" ".join(x for x in (("-", c["tag"], c.get("name") or "") if internal else ("-", plain(c)))
                            + (c["type"], "—", c["quantities"]) if x)
                  for c in conds))
    # the itemized lines by cost category, each section adding up to its breakdown row; {{labor_table}} and
    # {{material_table}} stay for a company's own template (every non-labor section rides in material_table)
    itemized_table = _itemized_block(ctx, rows, unit_prices=unit_prices)
    labor_table = _itemized_block(ctx, rows, unit_prices=unit_prices, keys={"labor"}, untitled={"labor"})
    material_table = _itemized_block(ctx, rows, unit_prices=unit_prices,
                                     keys={k for k, _ in _CATEGORY_ORDER if k != "labor"}, untitled={"material"})
    # the same rows as page one (the same reconciled cents and labels)
    proposal_total = _money_table(printed_rows, ("Base Bid Total (excludes alternates)" if alts else "Bid Total",
                                                 t["bid_total"]), currency)
    sig_left = (f"{submitter} · " if submitter else "") + f"{co.get('name') or _tt.SHORT} · Date"
    # one date format everywhere on the document (date_text): "Nov 14, 2026"
    issued, expires = date_text(ctx["issued"]), date_text(ctx["expiration"])
    plan_date, bid_due = date_text(p["plan_date"]), date_text(p["bid_due_date"])
    letterhead = letterhead_block({**co, "name": company_name}, logo_uri, doc_title,
                                  [f"Issued {issued}", f"Proposal expires {expires}"])
    # a header row with nothing to say is left off (no "—" rows); the project's name always prints
    info_rows = [("Project", p["name"])] + [(k, v) for k, v in (
        ("Address", p["address"]), ("Owner", p["owner"]), ("Architect", p["architect"]),
        ("Date of Plans", plan_date), ("Bid Due", bid_due)) if str(v or "").strip()]
    return {
        "company_name": company_name, "company_address": co.get("address") or "",
        "company_phone": co.get("phone") or "", "company_email": co.get("email") or "",
        "company_license": co.get("license") or "", "terms": ctx.get("terms") or "",
        "estimator_name": submitter,
        "project_name": p["name"], "project_address": p["address"], "project_owner": p["owner"],
        "architect": p["architect"], "plan_date": plan_date, "bid_due_date": bid_due,
        "client_name": gc.get("name") or "", "client_attn": gc.get("attn") or "",
        "client_address": gc.get("address") or "", "client_phone": gc.get("phone") or "",
        "client_email": gc.get("email") or "", "year": str(ctx["issued"])[:4],
        "doc_title": doc_title, "bid_date": issued, "expiration_date": expires,
        "valid_days": ctx.get("valid_days", ""), "base_bid": money(t["bid_total"]),
        "scope_line": ctx["scope_line"],
        "trade_label": ctx.get("trade_label") or "Scope of work",
        "prepared_by": ", ".join(x for x in (submitter, company_name) if x),
        "letterhead": letterhead, "client_block": client_block,
        "project_info": kv_block(info_rows),
        "cost_breakdown": cost_breakdown, "alternates_table": alternates_table,
        "inclusions": list_block(ctx["inclusions"]), "exclusions": list_block(ctx["exclusions"]),
        # the letterhead proposal: each finish by tag, product and rooms; exclusions and clarifications apart (an open
        # question answered as a clarification is kept on the exclusions list as "Clarification: …", BidTab.jsx)
        "scope_by_tag": list_block(list(ctx.get("scope_by_tag") or [])),
        # inclusions the Scope does not already state (the letterhead prints the scope, then what else is included)
        "inclusions_extra": list_block([x for x in ctx["inclusions"] if x not in set(ctx.get("scope_by_tag") or [])]),
        "exclusions_only": list_block([x for x in ctx["exclusions"] if not str(x).startswith(CLARIFICATION)]),
        "clarifications": list_block([str(x)[len(CLARIFICATION):].strip() for x in ctx["exclusions"] if str(x).startswith(CLARIFICATION)]
                                     + list(ctx.get("qualifications") or [])),
        "qualifications": list_block(ctx.get("qualifications") or []),
        "warranty": ctx.get("warranty") or "", "addenda": _with_included(list_block([re.sub(r"\b\d{4}-\d{2}-\d{2}\b", lambda m: date_text(m.group(0)), str(a)) for a in ctx["addenda"]]),
                                                                       ctx.get("addenda_included") or "", Block, e),
        "materials_table": materials_table, "labor_table": labor_table, "material_table": material_table,
        "itemized_table": itemized_table,
        "proposal_total": proposal_total,
        "bid_amount_table": _money_table([], (bid_label, t["bid_total"]), currency),
        # Internal review notes print only on an Internal draft; a client document never carries them (audit #6).
        "general_notes": list_block(internal_notes(ctx)) if ctx.get("mode") == "internal" else Block("", ""),
        "labor_only_note": (("all flooring material" if ctx.get("flooring_project", True) else "all material")
                            + " furnished by owner (OFCI); this proposal carries "
                            "installation, preparation, and sundries only.") if ctx["labor_only"] else "",
        "draft_banner": _internal_banner(ctx) if ctx.get("mode") == "internal" else Block("", ""),
        "signature": signature_block(sig_left, "Accepted by (Authorized Representative) · Date"),
        "page_break": PAGE_BREAK,
    }


def internal_notes(ctx: dict) -> list[str]:
    """Every review note an Internal draft prints: the open items the client document was held back for, then the
    estimator's notes (unmeasured items, alternates, untagged scope)."""
    held = [f"{b['label']}: {b['detail']}" for b in ctx.get("gate_blockers") or []]
    # every open item the banner names has its note (e2e round 2: the banner promised review notes that were not
    # there): the readiness checks still open, with the gate's own sentence where it has one
    checks = {str(w.get("label") or ""): w for w in ctx.get("gate_warnings") or []}
    # the workspace sends each open check with its own detail ("Every line reviewed::12 of 12 lines not reviewed."),
    # so a note says what is open, not only that something is (2026-10-31)
    details = ctx.get("open_details") or {}
    named = [f"{x}: {checks[x]['detail']}" if x in checks and checks[x].get("detail")
             else f"{x}: {details[x]}" if details.get(x) else f"{x}: still open in the workspace"
             for x in ctx.get("open_items") or []]
    others = [f"{w['label']}: {w['detail']}" for w in ctx.get("gate_warnings") or []
              if w.get("label") not in (ctx.get("open_items") or []) and w.get("detail")]
    return list(dict.fromkeys(held + named + list(ctx.get("warnings") or []) + others))


def _internal_banner(ctx: dict):
    from library_render import Block, e
    blocking = [i for i in (ctx.get("issues") or []) if i["severity"] == "block"] + list(ctx.get("gate_blockers") or [])
    named = list(dict.fromkeys([i["label"] for i in blocking] + list(ctx.get("open_items") or [])))
    why = ("Open items: " + "; ".join(named) + ". ") if named else ""
    lines = "; ".join(ctx.get("placeholder_lines") or [])
    stub = (f"Placeholder pricing — {lines}. " if lines else "Placeholder pricing. ") if ctx.get("stub") else ""
    where = " The review notes are listed at the end, under Internal review notes." if internal_notes(ctx) else ""
    text = "INTERNAL DRAFT — not for the client. " + stub + why + where.strip()
    return Block(f'<p class="draft otp-internal-banner">{e(text.strip())}</p>', text.strip())


def with_gate(ctx: dict, gate: dict | None) -> dict:
    """The context as the readiness gate (bid_gate.py) sees the project: anything it blocks on that the pricing alone
    cannot see (unreviewed AI suggestions, a takeoff not sent to the estimate) also keeps this an Internal draft."""
    extra = [b for b in (gate or {}).get("blockers") or []
             if b["key"] not in {i["key"] for i in ctx.get("issues") or []}]
    out = {**ctx, "gate_blockers": extra,
           "gate_warnings": [{"label": w.get("label", ""), "detail": w.get("detail", "")}
                             for w in (gate or {}).get("warnings") or [] if isinstance(w, dict)]}
    if extra:
        out["mode"] = "internal"
    return out


def as_internal(ctx: dict, open_items=None) -> dict:
    """The Internal draft. ``open_items``: the readiness checks still open in the app (the workspace's one checklist —
    unreviewed lines, terms, an unacknowledged warning…), named in the banner so the draft says why it is one. An item
    may carry its detail after "::" ("Every line reviewed::12 of 12 lines not reviewed."): the banner names the check,
    its review note says what is open."""
    named, details = [], {}
    for raw in open_items or []:
        label, _, detail = str(raw).partition("::")
        label, detail = " ".join(label.split())[:120], " ".join(detail.split())[:240]
        if not label or label in named:
            continue
        named.append(label)
        if detail:
            details[label] = detail
    named = named[:12]
    details = {k: v for k, v in details.items() if k in named}
    return {**ctx, "mode": "internal", **({"open_items": named} if named else {}), **({"open_details": details} if details else {})}


def for_send_override(ctx: dict, override: dict) -> dict:
    """An admin's logged override (outbound_docs.send): the CLIENT document goes out although items are open. The
    review notes stay off it — the override is the admin's decision, recorded on the project, not the GC's reading."""
    return {**ctx, "mode": "client", "override": dict(override)}


# ── the section builder (audit #74): the proposal as sections with toggles and a detail level ─────────────────────
# A template in "builder" mode is rendered from these snippets; "advanced" keeps the company's raw template code.
# The built-in layout reproduces library_render.DEFAULT_PROPOSAL exactly (tests pin it).
# "itemized" prints each line's quantity and amount; "itemized_units" adds its unit price, rounded to the cent, with the
# cents that rounding moves on one visible line per section (e2e round 2: unit prices printed to six decimals).
DETAIL_LEVELS = {"itemized": "Itemized — each line's quantity and amount, by labor, materials and equipment",
                 "itemized_units": "Itemized with unit prices — unit prices to the cent, their rounding on its own line",
                 "summary": "Summary — cost breakdown and quantities, no line items",
                 "lump_sum": "Lump sum — the bid amount only"}
ITEMIZED = ("itemized", "itemized_units")
SECTIONS = (   # key, label, always-on
    ("project_info", "Project information", False),
    ("scope", "Scope of work", False),
    ("warranty", "Warranty", False),
    ("price", "Bid price", True),
    ("alternates", "Alternates", False),
    ("addenda", "Addenda acknowledged", False),
    ("inclusions", "Inclusions", False),
    ("exclusions", "Exclusions", False),
    ("qualifications", "Qualifications (RFI assumptions)", False),
    ("quantities", "Materials & quantities", False),
    ("terms", "Terms and conditions", False),
    ("signature", "Acceptance and signature", False),
)
DEFAULT_LAYOUT = {"mode": "builder", "detail": "itemized", "sections": {k: True for k, _, _ in SECTIONS}}

_SNIPPETS = {
    "project_info": "## Project information\n{{project_info}}\n",
    "scope": ("## Trades bidding / scope of work\n{{trade_label}} — {{scope_line}}. Quantities per the plans; see the "
              "Materials & Quantities schedule in the bid breakdown.\n\n{{#scope_by_tag}}\n{{scope_by_tag}}\n{{/scope_by_tag}}\n\n"
              "{{#labor_only_note}}\n**Labor-only bid** — {{labor_only_note}}\n{{/labor_only_note}}\n"),
    "warranty": "{{#warranty}}\n## Warranty\n{{warranty}}\n{{/warranty}}\n",
    "alternates": ("{{#alternates_table}}\n## Alternates\nPriced separately and NOT included in the Base Bid Total. Each "
                   "amount is the change to the Base Bid if the alternate is accepted.\n{{alternates_table}}\n"
                   "{{/alternates_table}}\n"),
    "addenda": "{{#addenda}}\n## Addenda acknowledged\n{{addenda}}\n{{/addenda}}\n",
    "inclusions": "{{#inclusions}}\n## Inclusions\n{{inclusions}}\n{{/inclusions}}\n",
    "exclusions": "{{#exclusions}}\n## Exclusions\n{{exclusions}}\n{{/exclusions}}\n",
    "qualifications": "{{#qualifications}}\n## Qualifications\n{{qualifications}}\n{{/qualifications}}\n",
    "terms": "{{#terms}}\n## Terms and conditions\n{{terms}}\n{{/terms}}\n",
}


def clean_layout(raw) -> dict:
    """A stored or posted layout, normalized: known sections only, a known detail level, builder unless "advanced"."""
    raw = raw if isinstance(raw, dict) else {}
    on = raw.get("sections") if isinstance(raw.get("sections"), dict) else {}
    detail = raw.get("detail") if raw.get("detail") in DETAIL_LEVELS else "itemized"
    return {"mode": "advanced" if raw.get("mode") == "advanced" else "builder", "detail": detail,
            "sections": {k: (True if fixed else bool(on.get(k, True))) for k, _, fixed in SECTIONS}}


def builder_body(layout: dict | None = None) -> str:
    """The template body a builder layout prints. Sections switched off are left out; the detail level decides the price
    block and the second page (itemized lines, quantities only, or nothing but the amount)."""
    lay = clean_layout(layout or DEFAULT_LAYOUT)
    on, detail = lay["sections"], lay["detail"]
    part = lambda key: _SNIPPETS[key] + "\n" if on.get(key) else ""
    body = "{{letterhead}}\n{{draft_banner}}\n# {{project_name}}\n\n{{client_block}}\n\n"
    body += part("project_info") + part("scope") + part("warranty")
    body += ("## Bid prices / cost breakdown\n{{cost_breakdown}}\n\n" if detail != "lump_sum"
             else "## Bid price\n{{bid_amount_table}}\n\n")
    body += part("alternates") + part("addenda") + part("inclusions") + part("exclusions") + part("qualifications")
    page2 = ""
    if on.get("quantities"):
        page2 += "## Materials & Quantities\n{{materials_table}}\n\n"
    if detail in ITEMIZED:
        page2 += "{{itemized_table}}\n\n"
    if page2:
        page2 += "## Proposal total\n{{proposal_total}}\n\n" if detail != "lump_sum" else ""
        # flows on from page one: a forced page break left a page 85% blank whenever page one ran a few lines over
        # (e2e round 2); headings keep with what follows them and table rows never split (library_render.DOC_CSS)
        body += "# Bid breakdown — {{project_name}}\n\n" + page2
    body += part("terms")
    if on.get("signature"):
        body += "{{signature}}\n\n"
    body += "Expiration date of bid proposal: **{{expiration_date}}**\n\n---\n{{#prepared_by}}Prepared by {{prepared_by}} · {{/prepared_by}}{{bid_date}}\n"
    # an Internal draft's review notes, where its banner says they are: at the end
    body += "\n{{#general_notes}}\n## Internal review notes\n{{general_notes}}\n{{/general_notes}}\n"
    return body


def layout_for(template: dict | None, record: dict | None = None) -> dict | None:
    """The builder layout a proposal renders with: the template's, with the project's own section toggles over it.
    None when the template is raw code (advanced)."""
    tpl = template or {}
    base = tpl.get("layout")
    if base is None and not tpl.get("body"):
        base = DEFAULT_LAYOUT
    if base is None or clean_layout(base)["mode"] == "advanced":
        return None
    lay = clean_layout(base)
    mine = (record or {}).get("proposal_layout")
    if isinstance(mine, dict):
        lay["sections"].update({k: bool(v) for k, v in (mine.get("sections") or {}).items() if k in lay["sections"]
                                and not dict((x, f) for x, _, f in SECTIONS)[k]})
        if mine.get("detail") in DETAIL_LEVELS:
            lay["detail"] = mine["detail"]
    return lay


def _blank_trade(record) -> str:
    """A scope item with no trade is the document-built flooring path on a flooring job; on any other it is General's."""
    from project_scope import suite_packages
    return "flooring" if suite_packages(record or {}, "flooring") else "general"


def template_body(ctx: dict, template: dict | None = None) -> str:
    import library_render
    lay = layout_for(template, ctx.get("record_layout") and {"proposal_layout": ctx["record_layout"]})
    body = builder_body(lay) if lay else ((template or {}).get("body") or library_render.DEFAULT_PROPOSAL)
    # a company template copied from the old built-in wording says flooring on every job: it now names the project's
    # trades ({{trade_label}} is "Division 9 flooring" on a flooring job, owner 2026-10-31)
    body = body.replace("Division 9 flooring — {{scope_line}}.", "{{trade_label}} — {{scope_line}}.")
    # A company template copied from the old built-in layout (e2e round 2): its labor + materials tables become the
    # itemized sections by cost category, its forced page break (a near-blank page two) goes, and its review notes move
    # to the end, where an Internal draft's banner says they are.
    for old, new in _OLD_DEFAULT_PARTS:
        body = body.replace(old, new)
    if _OLD_NOTES in body:
        body = body.replace(_OLD_NOTES, "") + "\n" + _NOTES
    return body


_OLD_DEFAULT_PARTS = (
    ("## Labor\n{{labor_table}}\n\n## Materials\n{{material_table}}\n", "{{itemized_table}}\n"),
    ("{{page_break}}\n# Bid breakdown — {{project_name}}\n", "# Bid breakdown — {{project_name}}\n"),
    ("see the Materials & Quantities schedule on the following page.", "see the Materials & Quantities schedule in the bid breakdown."),
)
_OLD_NOTES = "{{#general_notes}}\n## General notes\n{{general_notes}}\n{{/general_notes}}\n"
_NOTES = "{{#general_notes}}\n## Internal review notes\n{{general_notes}}\n{{/general_notes}}\n"


def render_html(ctx: dict, template: dict | None = None, logo_uri: str = "") -> str:
    """The proposal as a complete HTML document, through ``template`` (a company-library
    proposal template; None = the built-in one)."""
    import library_render
    tpl = template or {}
    body = template_body(ctx, tpl)
    lay = layout_for(tpl, ctx.get("record_layout") and {"proposal_layout": ctx["record_layout"]})
    unit_prices = bool(lay and lay["detail"] == "itemized_units")
    title = tpl.get("doc_title") or "Bid Submittal Form"
    internal = ctx.get("mode") == "internal"
    if internal:
        # A company template written before Internal drafts may leave out the banner or the notes; an Internal draft
        # always carries both, so it can never pass for the client document.
        if "draft_banner" not in body:
            body = "{{draft_banner}}\n" + body
        if "general_notes" not in body:
            body += "\n## Internal review notes\n{{general_notes}}\n"
    html_body, _missing = library_render.render(body, template_fields(ctx, logo_uri, title, unit_prices=unit_prices))
    if internal:
        html_body = ('<div class="otp-watermark" aria-hidden="true">INTERNAL DRAFT</div>\n' + html_body)
    doc = library_render.document(("INTERNAL DRAFT — " if internal else "") + f"{ctx['project']['name']} — {title}", html_body)
    if internal:
        doc = doc.replace("</style>", _WATERMARK_CSS + "</style>", 1)
    return doc


_WATERMARK_CSS = """
.otp-watermark { position: fixed; top: 42%; left: -10%; right: -10%; text-align: center; transform: rotate(-30deg);
  font: 700 64pt Helvetica, Arial, sans-serif; letter-spacing: .08em; color: rgba(170, 40, 40, .13); z-index: 0;
  pointer-events: none; }
.otp-internal-banner { border: 1.5px solid #a33; padding: 6px 10px; border-radius: 3px; }
"""


def filename(record: dict | None, ctx: dict, ext: str) -> str:
    """What the file is called: the project and the label the button carries ("Proposal"), and INTERNAL DRAFT in front
    when it is one — a file a person attaches by name must say what it is."""
    import re as _re
    # punctuation dropped, the gaps it leaves closed ("Set E — Roof & Electrical" printed two double spaces)
    name = " ".join(_re.sub(r"[^\w \-]", " ", str((record or {}).get("name") or ctx["project"]["name"] or "")).split())[:60].strip() or "Project"
    return ("INTERNAL DRAFT - " if ctx.get("mode") == "internal" else "") + f"{name} Proposal.{ext}"


def sample_context() -> dict:
    """A fictional, fully-populated context for the template editor's live preview —
    the editor needs every block to show something without touching a real project."""
    t = {"labor_cost": 18450.0, "material_cost": 30120.0, "hard_material_cost": 30120.0,
         "labor_bid": 26357.14, "hard_material_bid": 43028.57, "travel_cost": 0.0, "tax": 2581.71,
         "tax_rate_pct": 6.0, "freight_rate_pct": 0.0, "overhead": 0.0, "overhead_pct": 0.0,
         "contingency": 0.0, "contingency_pct": 0.0, "bond": 0.0, "bond_pct": 0.0, "rounding_adj": 0.0,
         "bid_total": 71967.42, "labor_only": False}
    lines_l = [{"item": "Carpet tile installation", "finish_tag": "CPT-1", "qty": 1450, "unit": "sy",
                "unit_price": 9.86, "extended": 14297.0},
               {"item": "Luxury vinyl tile installation", "finish_tag": "LVT-1", "qty": 4100, "unit": "sf",
                "unit_price": 2.94, "extended": 12060.14}]
    lines_m = [{"item": "Carpet tile, 24x24", "finish_tag": "CPT-1", "qty": 1450, "unit": "sy",
                "unit_price": 18.40, "extended": 26680.0},
               {"item": "Luxury vinyl tile, 7x48", "finish_tag": "LVT-1", "qty": 4100, "unit": "sf",
                "unit_price": 3.99, "extended": 16348.57}]
    return {
        "company": {"name": _tt.COMPANY or "Acme Contracting", "contact": "Pat Manager",
                    "address": "100 Main Street, Springfield", "phone": "(555) 010-2000",
                    "email": "bids@acme.example"},
        "gc": {"name": "Sample General Contractors", "attn": "Jordan Builder",
               "address": "200 Commerce Way, Springfield", "email": "jordan@samplegc.example",
               "phone": "(555) 010-3000"},
        "submitter": "Sam Estimator",
        "project": {"name": "Sample Office Building", "address": "300 Center Ave, Springfield",
                    "owner": "Sample Holdings LLC", "architect": "Sample Design Studio",
                    "plan_date": "2026-09-15", "bid_due_date": "2026-10-20"},
        "scope_line": "carpet tile, lvt, resilient base", "trade_label": "Division 9 flooring",
        "scope_by_tag": ["CPT-1 Sampleco Modular carpet tile, 24x24: Offices 101-120 and Conference 130",
                         "LVT-1 Sampleco Luxury vinyl tile, 7x48: Corridors and Break Room — Selection pending — not in the total"],
        "conditions": [{"tag": "CPT-1", "type": "carpet tile", "product": "Modular carpet tile",
                        "allowance": None, "quantities": "13,050 SF"},
                       {"tag": "LVT-1", "type": "lvt", "product": "Luxury vinyl tile",
                        "allowance": "Selection pending — not in the total", "quantities": "4,100 SF"}],
        "labor_lines": lines_l, "material_lines": lines_m, "totals": t,
        "alternates": [{"label": "ALT 1", "description": "Upgrade LVT to a 20 mil wear layer",
                        "sign": "add", "total": 3250.0}],
        "labor_only": False, "stub": False,
        "inclusions": ["CPT-1 — carpet tile (13,050 SF)", "LVT-1 — lvt (4,100 SF)"],
        "exclusions": ["Moisture mitigation beyond the stated allowance", "Furniture moving"],
        "warranty": "One (1) year on installation workmanship from substantial completion.",
        "addenda": ["Addendum 1 — 2026-09-30"], "expiration": "2026-11-15", "valid_days": 30,
        "qualifications": ["Confirm LVT moisture limit: carried at 85% RH per the manufacturer"],
        "issued": date.today().isoformat(), "warnings": [],
    }


def html_to_pdf(html_path: Path, pdf_path: Path) -> bool:
    from pdf_render import html_to_pdf as render
    return render(html_path, pdf_path)


def _addenda_included(record: dict) -> str:
    """The proposal's "Addenda 1–3 acknowledged and included." (addenda_ack.included_sentence); "" when none qualifies."""
    try:
        import addenda_ack
        import bid_freeze
        from modules.estimator_guide import pipeline
        # a sent (locked) bid includes only what was priced into its latest freeze
        freeze = bid_freeze.latest(record["id"]) if record.get("id") and pipeline.bid_is_locked(record) else None
        return addenda_ack.included_sentence(record, freeze)
    except Exception:   # noqa: BLE001 - a sentence on the proposal, never a reason to fail it
        return ""


def _with_included(block, sentence: str, Block, e):
    """The Addenda acknowledged block with its sentence first (a block with no lines still prints the sentence)."""
    if not sentence:
        return block
    return Block(f'<p class="addenda-included">{e(sentence)}</p>' + block.html, sentence + ("\n" + block.text if block.text else ""))
