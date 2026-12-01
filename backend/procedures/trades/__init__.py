"""Every trade's spec, by name. Each module declares only its trade's pieces (procedures.spec.TradeSpec); the steps are
procedures.engine's. ``resolve`` also accepts aliases and falls back to procedures.spec.generic for any trade the
record names (a code family or schedule kind) without a dedicated spec."""
from __future__ import annotations

import re

from ..spec import TradeSpec, generic
from . import (counts, demolition, doors_windows, electrical, envelope, fire, finishes, interiors, linear, mechanical,
               plumbing, roofing, site, structure)

REGISTRY: dict[str, TradeSpec] = {}
for _mod in (finishes, doors_windows, electrical, plumbing, mechanical, fire, roofing, linear, counts, structure,
             envelope, interiors, site, demolition):
    for _spec in _mod.SPECS:
        _spec.check()
        assert _spec.name not in REGISTRY, _spec.name
        REGISTRY[_spec.name] = _spec

ALIASES = {a: s.name for s in REGISTRY.values() for a in (s.name, *s.aliases)}

# a record family / schedule kind -> the generic spec when no dedicated one claims it
_FAMILIES = ("floor", "base", "wall", "paint", "ceiling", "electrical", "plumbing", "mechanical", "fire", "door_hw", "other")
_SCHEDULE_KINDS = ("lighting_fixture", "electrical_equipment", "plumbing_fixture", "mechanical_equipment",
                   "air_distribution", "fire", "toilet_accessory", "equipment", "wall_type", "ceiling", "material",
                   "door", "window", "hardware")


def _key(name: str) -> str:
    return re.sub(r"[^a-z0-9]+", "_", str(name or "").lower()).strip("_")


def resolve(trade: str, measure_kind: str = "") -> TradeSpec | None:
    """The spec for a trade name or alias; a generic one for a record family / schedule kind ("generic:<x>" or the bare
    family / kind), with an optional measure kind; None when nothing names it."""
    key = _key(trade)
    if key in ALIASES:
        return REGISTRY[ALIASES[key]]
    bare = key.removeprefix("generic_")
    if bare in _FAMILIES:
        return generic(bare, families=(bare,), measure_kind=measure_kind)
    if bare in _SCHEDULE_KINDS:
        return generic(bare, schedule_kinds=(bare,), measure_kind=measure_kind)
    if key.startswith("generic_") and bare:
        words = r"\b" + r"\s+".join(re.escape(w) for w in bare.split("_")) + r"\b"
        return generic(bare, code_words=words, measure_kind=measure_kind or "count")
    return None


def names() -> list[str]:
    return sorted(REGISTRY)


def table() -> list[dict]:
    """One row per spec: what the report's per-trade table shows."""
    return [{"trade": s.name, "label": s.label, "dedicated": s.dedicated,
             "sheets": (s.title_any or "any plan") + f" [{','.join(s.disciplines) or 'any discipline'}]",
             "measure": s.measure + (f" {s.measure_args}" if s.measure_args else ""), "assign": list(s.assign),
             "quantity": list(s.quantity), "reconcile": list(s.reconcile)} for s in REGISTRY.values()]
