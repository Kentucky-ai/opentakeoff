"""What the bidder's trade IS, in one dependency-free file (the identity.py precedent).

Division 9 commercial FLOORING only. Out of scope (other trades): paint/coatings,
panels (acrylic / FRP / solid-surface), wall paneling, ceiling grid / acoustical
ceiling, drywall/gypsum board, and exterior/framed DECKING (a framer/carpentry
scope — even though a deck is underfoot, the bidder does interior hardwood FLOORING, not
decks). NOTE: wall TILE stays in scope (it's a flooring-trade finish, distinct from
wall PANELS), and interior hardwood/wood FLOORING stays in scope — the deck terms
below are specific so they never catch "wood flooring"/"hardwood". Owner-furnished
items are NOT excluded. Non-flooring finish tags (paint P-x, acrylic/wall panel
AC-x, acoustical ceiling ACT-x, wall covering WC-x). Floor tags (PT porcelain, PC
concrete, CPT, etc.) keep their own longer prefixes so they aren't caught by "P"/"AC".

Everything that answers "is this row ours?" reads THIS vocabulary: the parser's
scope derivation (pipeline), the cross-reference grading (engines/crossref), the
reconciliation RFI (engines/verification), and the derived bid-exclusion lines all
import from here — one rule, one file, so a keyword added here reclassifies every
surface at once. The keyword map keys are the human TRADE LABELS, and the derived
exclusion line ("PNT-1, PNT-2 — paint, by others") reads off the same dict that
hid the row.

This is a NEGATIVE test only. `row_scope` never consults the affirmative flooring
classifier (`pipeline._trade_flooring_type`) — a merely UNCLASSIFIABLE tag ("ZZ-9")
is still ours until an estimator says otherwise, visible and dismissible; only an
affirmative exclusion hit reads as another trade.
"""
from __future__ import annotations

import re
from contextvars import ContextVar
from types import SimpleNamespace

# Estimator-verdict / derived scope values for a FinishScheduleRow.
SCOPE_FLOORING = "flooring"
SCOPE_OTHER_TRADE = "other_trade"

# Runtime overrides are context-local; None reads the current company's saved
# setting. Classification never changes the affirmative flooring type ladder.
_CONFIGURED = ContextVar("trades_in_scope", default=None)


def configure(ours=None):
    """Set the trades we bid in this context; None restores company settings."""
    values = None if ours is None else frozenset(str(value).strip().lower() for value in ours)
    _CONFIGURED.set(values)


def in_scope(label: str) -> bool:
    values = _CONFIGURED.get()
    if values is None:
        import settings
        values = settings.get_settings().get("trades_in_scope") or ["flooring"]
    return str(label).strip().lower() in values


EXCLUDED_TAG_PREFIXES = {"FRP", "AC", "ACT", "ACP", "P", "PNT", "WC"}

# tag prefix → the trade it names (for the exclusion-line wording when a bare tag
# is all we have — no schedule row, no product text). ACP (acoustical ceiling
# panel) is its own entry because the prefix match is EXACT — "AC" never caught
# it, which is how an ACP-1 ceiling grid reached the Scope tab unexcluded
# (ceiling tile is never flooring scope).
PREFIX_TRADES = {
    "FRP": "wall panels", "AC": "wall panels", "ACT": "acoustical ceiling",
    "ACP": "acoustical ceiling", "P": "paint", "PNT": "paint", "WC": "wall covering",
}

# keyword → the TRADE it belongs to. A finish schedule routinely carries whole
# other trades — casework, wall protection, window treatments, hollow metal
# (never flooring-trade scope) — and a per-tag scope derivation must not
# adopt them. "plastic laminate" is the CASEWORK material; bare "laminate" stays
# untouched so laminate FLOORING is never caught. "wallcovering" spelled solid is
# common on schedules. The deck terms are specific so "hardwood"/"wood flooring"
# is never caught.
EXCLUDED_TRADES: dict[str, tuple[str, ...]] = {
    "paint": ("kilz", "paint", "interior latex", "eggshell", "semi-gloss"),
    "acoustical ceiling": ("ceiling grid", "acoustic ceiling", "acoustical ceiling",
                           "ceiling tile", "act ceiling",
                           # Some sets write "2x2 Lay In Ceiling Panel and
                           # Grid System" — panel-and-grid wording, no keyword above
                           "ceiling panel", "lay in ceiling", "lay-in ceiling"),
    "wall covering": ("wall covering", "wallcovering"),
    "wall panels": ("fiberglass reinforced", "frp panel", "frp", "acrylic panel",
                    "wall panel", "paneling", "solid surface", "solid-surface",
                    "wall cladding"),
    "drywall": ("gypsum board", "drywall"),
    "decking": ("decking", "deck board", "composite deck", "wood deck", "deck plank",
                "deck tile", "pressure-treated deck", "deck framing", "trex"),
    "wall protection": ("wall protection", "corner guard", "crash rail"),
    "casework": ("casework", "millwork", "cabinet", "countertop", "counter top",
                 "plastic laminate"),
    "hollow metal": ("hollow metal",),
    "window treatments": ("window treatment", "roller shade", "window shade", "blinds"),
    "visual display boards": ("markerboard", "marker board", "tackboard", "tack board"),
    "toilet partitions": ("toilet partition",),
}

# Paint-brand names classify ONLY from a row's own TEXT (description/product),
# never from the manufacturer field. Seen live: the
# extraction smeared manufacturer "Sherwin Williams" across EVERY schedule row —
# including "4A · Rubber Base" (category `base`, squarely flooring scope) — and the
# brand keyword folded real base scope into the paint group. A brand in the
# DESCRIPTION ("Sherwin Williams ProMar 200") still reads as paint; a brand in
# the manufacturer column is an extraction artifact until the text agrees.
# Same principle the Armstrong rule already pinned: a manufacturer alone never
# classifies a row.
_BRAND_KEYWORDS = ("sherwin", "benjamin moore")

# Flat back-compat view (order is not load-bearing — every consumer does `any(...)`).
# Brands ride along here because `is_excluded(tag, name=...)` callers pass TEXT
# blobs, where a brand hit is legitimate.
EXCLUDED_KEYWORDS: tuple[str, ...] = tuple(
    k for kws in EXCLUDED_TRADES.values() for k in kws) + _BRAND_KEYWORDS

# Wood base is Division 6 finish carpentry — the bidder does not install it (the
# pipeline's scope-item pass says the same). It is the ONE exclusion
# that must outrank the extractor's category, because a wood-base row is
# CORRECTLY categorized `base` ("WB-1 · base · White Oak Wood Base" — where
# the old tag-spelling key let it through). Detection reads
# the row's own text: a wood word AND a base word together, with wood-LOOK
# guards so a rubber base in a woodgrain finish is never caught.
WOOD_BASE_TRADE = "wood base (finish carpentry)"
_WOOD_LOOK_GUARDS = ("wood grain", "woodgrain", "wood-grain", "wood look", "wood-look", "wood effect")
_WOOD_WORDS_RE = re.compile(r"\b(wood|hardwood|oak|maple|poplar|birch|walnut|pine|mdf)\b")


def is_wood_base(text: str) -> bool:
    t = (text or "").lower()
    if "base" not in t:
        return False
    for g in _WOOD_LOOK_GUARDS:
        t = t.replace(g, " ")
    return bool(_WOOD_WORDS_RE.search(t))


# The extraction's controlled-vocab category values that name another trade outright
# (mirrors the check in pipeline._trade_flooring_type — the two must agree).
_CATEGORY_TRADES = {"paint": "paint", "wall_panel": "wall panels", "wall_covering": "wall covering"}

# …and the categories that AFFIRMATIVELY name the bidder's trade. A row the extractor
# itself categorized as base/carpet/tile/… is ours no matter what keyword lurks
# in its text — "wall base is never caught" generalized to every flooring
# category (the smeared-manufacturer case above is why this must outrank).
_FLOORING_CATEGORIES = {"carpet", "tile", "vct", "resilient", "transition", "base"}


def trade_label(tag: str = "", name: str = "", manufacturer: str = "") -> str:
    """The trade label this tag/text belongs to, or "" when it reads as ours.

    Product/trade keywords read name + manufacturer (a manufacturer of "Trex"
    IS decking); paint BRAND names read the name text only — see
    _BRAND_KEYWORDS for the smeared-manufacturer incident that forced the
    split."""
    prefix = re.match(r"[A-Z]+", (tag or "").upper())
    if prefix and prefix.group(0) in EXCLUDED_TAG_PREFIXES:
        return PREFIX_TRADES[prefix.group(0)]
    blob = f"{name} {manufacturer}".lower()
    for trade_label, kws in EXCLUDED_TRADES.items():
        if any(k in blob for k in kws):
            return trade_label
    if any(b in (name or "").lower() for b in _BRAND_KEYWORDS):
        return "paint"
    return ""


def exclusion_hit(tag: str = "", name: str = "", manufacturer: str = "") -> str:
    """A vocabulary hit only when the company does not bid that trade."""
    label = trade_label(tag, name, manufacturer)
    return "" if label and in_scope(label) else label


def is_excluded(tag: str = "", name: str = "", manufacturer: str = "") -> bool:
    return bool(exclusion_hit(tag, name, manufacturer))


def row_trade(row) -> str:
    """Trade label for one FinishScheduleRow, "" when it reads as ours.

    Reads tag + category + description/product/manufacturer — deliberately NOT
    `location` (a Location of "Ceilings" on a base row would false-positive) and NOT
    `remarks` (by-others remarks are verification._NOT_OUR_INSTALL's job)."""
    if row is None:
        return ""
    cat = re.sub(r"[^a-z0-9]+", "_", str(getattr(row, "type", "") or "").lower()).strip("_")
    if cat in _CATEGORY_TRADES:
        return _CATEGORY_TRADES[cat]
    # BEFORE the category-outranks rule: a wood-base row is correctly
    # categorized `base`, and `base` alone must not launder Div 6 carpentry
    # into flooring scope (see is_wood_base above).
    if is_wood_base(" ".join(filter(None, [getattr(row, "description", "") or "",
                                           getattr(row, "product", "") or ""]))):
        return WOOD_BASE_TRADE
    if cat in _FLOORING_CATEGORIES:
        return ""       # the extractor's own category says OURS — outranks any keyword
    return trade_label(
        getattr(row, "tag", "") or "",
        " ".join(filter(None, [getattr(row, "description", "") or "",
                               getattr(row, "product", "") or ""])),
        getattr(row, "manufacturer", "") or "",
    )


def _as_row(row):
    """Accept a FinishScheduleRow OR the raw extraction dict it came from."""
    if isinstance(row, dict):
        return SimpleNamespace(**row)
    return row


def affirmed_ours(rows) -> set[str]:
    """Normalized tags a SCHEDULE ROW affirmatively claims for our trade.

    ``row_trade`` already rules that the extractor's own CATEGORY outranks any
    keyword ("a row categorized base/carpet/tile/... is ours"). That ruling only
    reached callers holding a row. The callers holding a BARE TAG — the parser's
    room-tag filter and its scope-item mint — ran the prefix test alone, so
    a WC-3 row (3x6 white subway, category `tile`, squarely flooring-trade
    tile scope) was thrown out by the "WC" = wall-covering prefix before anything
    could look at its row. The schedule row said tile on the same page.

    Pass the parsed schedule (rows or raw dicts) through here and hand the result
    to the bare-tag callers so one vocabulary decides, once.
    """
    out: set[str] = set()
    for r in rows or []:
        row = _as_row(r)
        tag = str(getattr(row, "tag", "") or "").upper().replace(" ", "")
        if tag and (not row_trade(row) or in_scope(row_trade(row))):
            out.add(tag)
    return out


def row_scope(row) -> str:
    """SCOPE_FLOORING | SCOPE_OTHER_TRADE for a schedule row. An estimator verdict
    stored on ``row.scope`` (the `schedule_row_scope` decision) outranks the derived
    vocabulary in BOTH directions — "this is ours" resurrects a hidden row exactly as
    "not ours" dismisses a visible one."""
    v = str(getattr(row, "scope", "") or "").strip()
    if v in (SCOPE_FLOORING, SCOPE_OTHER_TRADE):
        return v
    label = row_trade(row)
    return SCOPE_OTHER_TRADE if label and not in_scope(label) else SCOPE_FLOORING
