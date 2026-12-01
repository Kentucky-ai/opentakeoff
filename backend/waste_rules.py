"""The waste ladder — where a condition's finish waste % comes from.

Every estimator can keep their own default; the company sets one for everyone else.
In order, the first rung that applies wins:

  1. layout     — a real layout exists, so the layout IS the waste and no % rides on top.
                  Today that is roll goods (carpet / sheet vinyl / rubber): the finish prices
                  its cut plan (engines/takeoff.py _roll_plan_qty). Membranes (#363/#364) and
                  tile layouts join this rung when they land.
  2. condition  — the estimator set it on this condition (an edit, a play, an accepted row).
  3. estimator  — the estimator's own default, kept per person in user_prefs.json.
  4. company    — the company default, settings.default_waste_pct.

Rungs 3 and 4 are STAMPED onto the finish row when a condition is minted (`waste_pct` +
`waste_src` + `waste_by`), never resolved at read time. So every reader that already reads
`waste_pct` (commit, run_takeoff, totals, xlsx, capture, the MCP server) keeps working
unchanged, and a default changed tomorrow never silently re-prices a bid priced today — the
estimator re-applies it on purpose. A condition minted before the ladder existed carries no
`waste_default`, so nothing here ever touches it: existing bids keep their stored waste.

File-based like settings.py; WORKSPACE_DIR read at call time (tests patch config).
Mirrors frontend/src/lib/waste.js — scripts/test_waste.mjs and tests/test_waste_rules.py pin
the same cases.
"""
from __future__ import annotations
import durable

import json
import os
import tempfile
from pathlib import Path
from typing import Any, Optional

import config
import settings as settings_mod

# The company rung when the settings file predates the key (settings.DEFAULTS carries it too).
COMPANY_FALLBACK_PCT = 0.0

# A person's own default before they have saved one. Empty: everyone starts on the
# company rung until they set their own.
SEED_PREFS: dict[str, dict[str, Any]] = {}

# Flooring types whose finish is laid from a roll — the cut plan is the waste (rung 1).
# MIRRORS lib/rollgoods.js ROLL_FLOORING_TYPES and engines/takeoff.py _ROLL_TYPES.
ROLL_TYPES = frozenset({"carpet", "sheet_vinyl", "rubber"})
# Types whose primary material is not a cut field good: a transition is bought in sticks
# (the drop is the waste, _book_sticks), stairs are labor + counted pieces. No default % is
# stamped on them — the estimator types one if wanted.
NO_DEFAULT_TYPES = frozenset({"transition", "stairs"})
# Counted things are bought by the count: no default % on top (trade checks 2026-11-21: 32 anchor bolts became 33.6). A %
# typed on the condition still applies. MIRRORS lib/waste.js COUNTED.
COUNTED = frozenset({"count", "each"})
# The row that carries a condition's waste. MIRRORS lib/buildup.js primaryRole.
_PRIMARY_ROLE = {"base": "base", "transition": "transition"}
SOURCES = ("layout", "condition", "estimator", "company")


def _path() -> Path:
    return Path(config.WORKSPACE_DIR) / "user_prefs.json"


def _read_all() -> dict[str, dict]:
    from collab import workspace
    if workspace.enabled(): return workspace.read_json(_path(), {})
    p = _path()
    if not p.exists():
        return {}
    try:
        data = json.loads(p.read_text())
        return data if isinstance(data, dict) else {}
    except Exception:
        return {}    # a corrupt file falls back to the seeds rather than 500ing the canvas


def _write_all(data: dict) -> None:
    from collab import workspace
    if workspace.enabled(): return workspace.write_json(_path(), data)
    p = _path()
    p.parent.mkdir(parents=True, exist_ok=True)
    fd, tmp = tempfile.mkstemp(dir=str(p.parent), prefix=".user_prefs.", suffix=".tmp")
    with os.fdopen(fd, "w") as f:
        json.dump(data, f, indent=2, sort_keys=True)
    durable.replace(tmp, p)


def _clean_pct(v) -> Optional[float]:
    """A waste percent as typed (8 == 8%). None/blank clears it; negatives floor at 0;
    anything over 100 is refused (a fraction typed as a percent reads 0.08, not 8, and a
    percent typed as a fraction would read 800 — both are caught by the UI hint, only the
    impossible one is refused here)."""
    if v is None or (isinstance(v, str) and not v.strip()):
        return None
    f = float(v)
    if f > 100:
        raise ValueError("waste % must be 0–100")
    return round(max(0.0, f), 4)


def get_prefs(name: str) -> dict[str, Any]:
    """This person's saved prefs, seeds filled in for keys they never saved."""
    saved = _read_all().get(name or "", {}) if name else {}
    return {**SEED_PREFS.get(name or "", {}), **saved}


from collab.workspace import synchronized

@synchronized("waste_rules")
def set_prefs(name: str, **fields: Any) -> dict[str, Any]:
    """Patch this person's prefs. `default_waste_pct` = None clears it back to the seed /
    company rung. Unknown keys are ignored."""
    if not name:
        raise ValueError("sign in to keep your own default")
    data = _read_all()
    mine = dict(data.get(name, {}))
    if "default_waste_pct" in fields:
        v = _clean_pct(fields["default_waste_pct"])
        if v is None:
            mine.pop("default_waste_pct", None)
            # clearing a SEEDED value has to be stated, or the seed comes straight back
            if "default_waste_pct" in SEED_PREFS.get(name, {}):
                mine["default_waste_pct"] = None
        else:
            mine["default_waste_pct"] = v
    data[name] = mine
    _write_all(data)
    return get_prefs(name)


def company_default_pct() -> float:
    """The company rung, as a PERCENT (8.0)."""
    try:
        v = settings_mod.get_settings().get("default_waste_pct", COMPANY_FALLBACK_PCT)
        return float(COMPANY_FALLBACK_PCT if v is None else v)
    except Exception:
        return COMPANY_FALLBACK_PCT


def resolve(name: str) -> dict[str, Any]:
    """Rungs 3 → 4 for this person: {pct (FRACTION), source, by, mine_pct, company_pct}
    — the two percents as typed (8.0), `pct` as the build-up row stores it (0.08)."""
    company = company_default_pct()
    mine = get_prefs(name).get("default_waste_pct") if name else None
    if mine is not None:
        return {"pct": round(float(mine) / 100.0, 6), "source": "estimator", "by": name,
                "mine_pct": float(mine), "company_pct": company}
    return {"pct": round(company / 100.0, 6), "source": "company", "by": "",
            "mine_pct": None, "company_pct": company}


def actor_for(user: dict | None, project: dict | None = None) -> str:
    """Whose default a server-minted condition takes: the signed-in estimator; for the MCP
    agent / service / anonymous callers, the project's owner (the agent works FOR the
    estimator whose bid it is). '' when nobody is known — the company rung then applies."""
    name = (user or {}).get("name", "") or ""
    if name and (user or {}).get("role") not in ("agent", "service") and name in config.ROSTER:
        return name
    p = project or {}
    b = p.get("bid") or {}
    for who in (p.get("owner"), p.get("assigned_to"), b.get("claimed_by")):
        if who and who in config.ROSTER:
            return who
    return ""


def condition_stamp(dflt: dict) -> dict:
    """The `waste_default` a NEW condition carries — {pct, source, by}: the minting
    estimator's rung 3/4, whatever the type. The TYPE is read when the stamp is applied
    (apply_to_condition), so a condition retyped to roll goods drops to the layout rung and
    one retyped back takes this default again."""
    return {"pct": float(dflt["pct"]), "source": dflt["source"], "by": dflt.get("by", "")}


def primary_row(rows: list[dict], flooring_type: str) -> Optional[dict]:
    want = _PRIMARY_ROLE.get(flooring_type or "", "finish")
    return next((r for r in rows if r.get("role") == want), None) \
        or next((r for r in rows if r.get("role") == "finish"), None)


def apply_to_condition(cond: dict) -> bool:
    """Stamp a condition's `waste_default` onto its primary row, in place. True if it
    changed anything. MIRRORS lib/waste.js applyWasteDefault — the rules, in order:

      • no `waste_default` on the condition (minted before the ladder) → never touched;
      • a row with a `waste_src` of "condition" is the estimator's — never touched;
      • a row with no source but a non-zero waste was set by someone (a play, the agent's
        accepted row, a typed number) → marked "condition", value kept;
      • a default-sourced row (estimator / company / layout, or no source at 0) takes the
        condition's CURRENT rung for its type: a type changed to roll goods drops to the
        layout rung at 0, and back again takes the stamped default."""
    stamp = cond.get("waste_default")
    if not isinstance(stamp, dict):
        return False
    ft = (cond.get("flooring_type") or "unknown").strip().lower()
    row = primary_row(cond.get("buildup") or [], ft)
    if row is None:
        return False
    src = row.get("waste_src") or ""
    if src == "condition":
        return False
    if not src and float(row.get("waste_pct") or 0) > 0:
        row["waste_src"] = "condition"
        return True
    if ft in NO_DEFAULT_TYPES or cond.get("measure_kind") in COUNTED:
        return False
    if ft in ROLL_TYPES:
        want = {"waste_pct": 0.0, "waste_src": "layout", "waste_by": ""}
    else:
        want = {"waste_pct": float(stamp.get("pct") or 0), "waste_src": stamp.get("source") or "company",
                "waste_by": stamp.get("by") or ""}
    if all(row.get(k) == v for k, v in want.items()):
        return False
    row.update(want)
    return True
