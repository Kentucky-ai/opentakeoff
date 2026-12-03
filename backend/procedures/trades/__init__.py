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
    if str(trade or "").strip().lower().startswith("model:"):
        return model_spec(str(trade).strip()[6:])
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


def model_spec(slug: str) -> TradeSpec | None:
    """A takeoff for any drawing model in the company's My models, built from its catalogue row (owner 2026-12-03: "if i
    add an HVAC equipment and duct model tomorrow that should just work on an m101 page that i call it on"). No discipline
    or sheet-type gate: the person names the page. It needs the sheet's scale (the model is shown the sheet at a known
    size); its classes tie to the set's schedules and legends by their words."""
    import dataclasses
    try:
        import plan_models
        m = plan_models.spec(slug)
    except Exception:  # noqa: BLE001 - not a model this company has
        return None
    if not m.get("generic"):
        return None
    words = [str(c).replace("_", " ").strip() for c in m.get("classes") or [] if str(c).strip()]
    code_words = (r"\b(" + "|".join(re.escape(w).replace(r"\ ", r"\s+") for w in words) + r")\b") if words else ""
    base = generic(slug, code_words=code_words, measure_kind="count", label=m["noun"])
    extra = {}
    home = _object_trade(m)
    if home is not None:
        # a catalogue model of an object a trade already owns (a "Window & storefront detector" finds windows, the doors
        # and windows trade's): its finds are booked to that trade, never to a trade named after the model (UI run
        # 2026-12-03: windows booked to a "Window detector" trade instead of Doors & windows)
        extra = {"condition_trade": home.condition_trade, "package_trade": home.package_trade}
    return dataclasses.replace(base, name=f"model:{slug}", disciplines=(), sheet_types=(), needs_scale=True,
                               title_any="", title_not="", **extra).check()


def _object_trade(m: dict) -> TradeSpec | None:
    """The trade whose object a catalogue model finds, by its name and classes (plan_models.object_for over the built-in
    objects only: windows -> doors_windows, walls -> framing, doors -> doors_windows); None for an object no trade owns
    (an HVAC diffuser model keeps its own trade)."""
    try:
        import plan_models
        said = " ".join([str(m.get("noun") or "")] + [str(c).replace("_", " ") for c in m.get("classes") or []])
        obj = plan_models.object_for(said, catalogue=False)
        if not obj:
            return None
        trade = plan_models.takeoff_objects(catalogue=False)[obj]["trade"]
    except Exception:  # noqa: BLE001 - no registry: the model's own trade
        return None
    spec = REGISTRY.get(ALIASES.get(_key(trade), ""))
    return spec if spec is not None and spec.condition_trade else None


# words a person says for a group of trades (owner 2026-12-03: "Run a HVAC takeoff" must work)
GROUPS = {"hvac": ("mechanical", "hvac_ductwork"), "plumbing": ("plumbing_fixtures", "plumbing_piping"), "mep": ("mechanical", "hvac_ductwork", "plumbing_fixtures", "electrical"),
          "fire_protection": ("fire_sprinkler", "fire_alarm"), "life_safety": ("fire_alarm", "fire_sprinkler")}
_FILLER = re.compile(r"\b(run|do|start|make|please|can|you|a|an|the|my|our|full|whole|complete|all|every|for|of|on|in|this|"
                     r"that|sheet|sheets|page|plan|plans|set|takeoff|takeoffs|take|off|quantities|quantity|count|counts|"
                     r"measure|measuring|find|estimate|scope|trade|work)\b", re.I)


def for_words(text: str) -> list[str]:
    """The trade(s) a person's words name: "HVAC" -> mechanical + hvac_ductwork, "floor finishes" -> floors,
    "sprinkler heads" -> fire_sprinkler. Nothing is refused: words no trade claims become a generic count of what the
    set's own schedules, legends and labels call by those words (generic:<words>)."""
    cleaned = _FILLER.sub(" ", re.sub(r"\b[A-Z]{1,3}-?\d{1,4}(\.\d+)?\b", " ", str(text or "")))   # A101, M-201
    key = _key(cleaned)
    if not key:
        return []
    words = key.split("_")
    variants = lambda k: (k, k[:-1] if k.endswith("s") else k + "s", k[:-2] if k.endswith("es") else k)  # noqa: E731
    for n in range(len(words), 0, -1):          # the longest run of words that names a trade or group
        for i in range(len(words) - n + 1):
            for k in variants("_".join(words[i:i + n])):
                if k in GROUPS:
                    return list(GROUPS[k])
                if k in ALIASES:
                    return [ALIASES[k]]
    for w in sorted(words, key=len, reverse=True):   # a word of a trade's label ("ductwork and piping")
        if len(w) > 3:
            hit = [s.name for s in REGISTRY.values() if re.search(r"\b" + re.escape(w) + r"s?\b", s.label, re.I)]
            if len(hit) == 1:
                return hit
    spec = resolve(key) or resolve("generic_" + key)
    return [spec.name] if spec else []


def names() -> list[str]:
    return sorted(REGISTRY)


def table() -> list[dict]:
    """One row per spec: what the report's per-trade table shows."""
    return [{"trade": s.name, "label": s.label, "dedicated": s.dedicated,
             "sheets": (s.title_any or "any plan") + f" [{','.join(s.disciplines) or 'any discipline'}]",
             "measure": s.measure + (f" {s.measure_args}" if s.measure_args else ""), "assign": list(s.assign),
             "quantity": list(s.quantity), "reconcile": list(s.reconcile)} for s in REGISTRY.values()]
