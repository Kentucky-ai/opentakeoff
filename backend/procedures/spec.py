"""A trade procedure's spec: only the pieces that differ between trades. The 8 steps are the same for every trade
(procedures.engine); a spec says which sheets, which codes, which measure tool, how a measured item finds its
condition, and which quantity / reconcile rules apply.

A trade without a dedicated spec still runs: ``generic(...)`` builds one from the record's own code families and
schedule kinds (``resolve`` does this for any family / schedule kind / measure kind it is given)."""
from __future__ import annotations

import re
from dataclasses import dataclass, field, replace

MEASURE_KINDS = ("area", "linear", "count", "volume")
UNITS = {"area": "SF", "linear": "LF", "count": "EA", "volume": "CY"}

# assign rules (procedures.assign), tried in order for each measured item
ASSIGN_RULES = ("scope_key", "label_code", "room_finish", "hatch", "callout", "symbol", "mark", "linetype", "tool", "single_code")
# quantity rules (procedures.quantities)
QUANTITY_RULES = ("waste", "openings", "both_faces", "slope", "hip_valley", "laps", "per_room", "volume", "base",
                  "transitions", "trim_lf", "squares", "schedule_area")
RECONCILE_RULES = ("rows_without_quantity", "quantity_without_row", "rooms_without_finish", "printed_vs_measured",
                   "schedule_qty")


@dataclass(frozen=True)
class TradeSpec:
    name: str
    label: str
    condition_trade: str = ""             # the trade on the conditions ("" = flooring, the document-built path)
    package_trade: str = ""               # the work package trade (main._trade_package_id)
    families: tuple = ()                  # record code families (project_record.classify)
    schedule_kinds: tuple = ()            # record schedule kinds whose rows define this trade's codes
    legend_kinds: tuple = ()              # legend entry kinds (hatch, symbol, linetype, walltype, ceiling)
    legend_title: str = ""                # regex a legend's title must match (one legend family per trade)
    code_words: str = ""                  # regex over a code's label / row / legend text that puts it in scope
    code_not: str = ""                    # regex that takes a code out of scope (fire alarm vs sprinkler)
    disciplines: tuple = ("architectural", "interiors")
    sheet_types: tuple = ("plans",)
    title_any: str = ""                   # a sheet title (block or view) must match this
    title_not: str = ""                   # ... and must not match this
    prefer: str = ""                      # ranked first among the sheets that pass
    one_per_level: bool = False           # a floor plan and its finish plan of one level: keep the preferred one
    job_wide: bool = False                # the measure tool finds its own sheets
    needs_scale: bool = True
    measure: str = "canvas"               # procedures.measure adapter
    measure_args: dict = field(default_factory=dict)
    measure_kind: str = "area"
    assign: tuple = ("tool",)
    quantity: tuple = ("waste",)
    reconcile: tuple = ("rows_without_quantity", "quantity_without_row")
    params: dict = field(default_factory=dict)   # per-trade constants (pitch default None, lap inches, depth)
    dedicated: bool = True
    aliases: tuple = ()
    also_trades: tuple = ()               # other condition trades the measure tool books this trade under

    @property
    def unit(self) -> str:
        return UNITS.get(self.measure_kind, "EA")

    def with_(self, **kw) -> "TradeSpec":
        return replace(self, **kw)

    def check(self) -> "TradeSpec":
        assert self.measure_kind in MEASURE_KINDS, self.measure_kind
        assert all(r in ASSIGN_RULES for r in self.assign), self.assign
        assert all(r in QUANTITY_RULES for r in self.quantity), self.quantity
        assert all(r in RECONCILE_RULES for r in self.reconcile), self.reconcile
        for rx in (self.legend_title, self.code_words, self.code_not, self.title_any, self.title_not, self.prefer):
            re.compile(rx)
        return self


# The generic path: measure kind -> the generic measure tool and its rules.
GENERIC_BY_KIND = {
    "count": dict(measure="count_marks", assign=("mark", "symbol", "tool", "single_code"), quantity=("per_room",),
                  needs_scale=False, reconcile=("rows_without_quantity", "quantity_without_row", "schedule_qty")),
    "area": dict(measure="canvas", assign=("scope_key", "room_finish", "hatch", "tool", "single_code"),
                 quantity=("waste",), reconcile=("rows_without_quantity", "quantity_without_row")),
    "linear": dict(measure="systems", assign=("linetype", "tool", "single_code"), quantity=("waste",),
                   reconcile=("rows_without_quantity", "quantity_without_row")),
    "volume": dict(measure="canvas", assign=("tool", "single_code"), quantity=("volume", "waste"),
                   reconcile=("rows_without_quantity", "quantity_without_row")),
}
_KIND_OF_SCHEDULE = {"lighting_fixture": "count", "electrical_equipment": "count", "plumbing_fixture": "count",
                     "mechanical_equipment": "count", "air_distribution": "count", "fire": "count",
                     "toilet_accessory": "count", "equipment": "count", "door": "count", "window": "count",
                     "hardware": "count", "wall_type": "linear", "ceiling": "area", "material": "area",
                     "room_finish": "area"}
_KIND_OF_FAMILY = {"floor": "area", "base": "linear", "wall": "area", "paint": "area", "ceiling": "area",
                   "electrical": "count", "plumbing": "count", "mechanical": "count", "fire": "count",
                   "door_hw": "count", "other": "count"}


def generic(name: str, *, families=(), schedule_kinds=(), measure_kind: str = "", code_words: str = "",
            disciplines=(), label: str = "") -> TradeSpec:
    """A spec built purely from the record: the codes of these families / schedule kinds, the generic measure tool for
    the measure kind (count: count_takeoff of the schedule marks; area / volume: the trade's shapes on the canvas;
    linear: drawn networks by legend linetype)."""
    kind = measure_kind or next((_KIND_OF_SCHEDULE[k] for k in schedule_kinds if k in _KIND_OF_SCHEDULE), "") or \
        next((_KIND_OF_FAMILY[f] for f in families if f in _KIND_OF_FAMILY), "count")
    from project_record.sheets import FAMILY_DISCIPLINES
    discs = tuple(disciplines) or tuple(sorted({d for f in families for d in FAMILY_DISCIPLINES.get(f, ())})) or ()
    trade = re.sub(r"[^a-z0-9]+", "_", (name or "generic").lower()).strip("_") or "generic"
    return TradeSpec(name=f"generic:{trade}", label=label or name.replace("_", " "), condition_trade=trade,
                     package_trade=trade, families=tuple(families), schedule_kinds=tuple(schedule_kinds),
                     code_words=code_words, disciplines=discs, sheet_types=("plans",), measure_kind=kind,
                     dedicated=False, **GENERIC_BY_KIND[kind]).check()
