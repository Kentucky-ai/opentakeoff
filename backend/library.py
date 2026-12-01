"""Materials library + project templates — the reuse spine.

Two small JSON files under the workspace (runtime user data; gitignored, and the
deploy rsync excludes workspace/ so live data on the host is never clobbered):

  • materials_library.json — favorites you ⭑-save to pull into any project.
  • project_templates.json  — opt-in snapshots of a finished job's conditions +
    materials, re-applied as editable starting rows on a new project.

Files mode uses a process lock and atomic replacements. Explicit replica mode
uses shared Postgres documents and transaction advisory locks.
Dollars never reach git (workspace only).
"""
from __future__ import annotations
import durable

import json
import os
import threading
import uuid
from fastapi import HTTPException
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Optional

from config import WORKSPACE_DIR

MATERIALS_FILE = WORKSPACE_DIR / "materials_library.json"
TEMPLATES_FILE = WORKSPACE_DIR / "project_templates.json"
PLAYS_FILE = WORKSPACE_DIR / "condition_plays.json"
STAMPS_FILE = WORKSPACE_DIR / "stamp_library.json"

from collab.workspace import Lock
_LOCK = Lock("library")

# Project-line fields that don't belong on a reusable spec.
_PROJECT_ONLY = ("id", "qty", "condition_tag", "added_at")
# The spec fields we keep when saving a material to the library / a template.
_KEEP = ("name", "vendor", "code", "category", "size", "spec", "unit", "price",
         "source", "description", "facets", "notes")


def _now() -> str:
    return datetime.now(timezone.utc).isoformat()


def _read(path: Path, default: dict) -> dict:
    from collab import workspace
    if workspace.enabled(): return workspace.read_json(path, dict(default))
    if not path.exists():
        return dict(default)
    try:
        return json.loads(path.read_text())
    except (ValueError, OSError):
        return dict(default)


def _write(path: Path, data: dict) -> None:
    from collab import workspace
    if workspace.enabled(): return workspace.write_json(path, data)
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(path.suffix + ".tmp")
    tmp.write_text(json.dumps(data, indent=2))
    durable.replace(tmp, path)


def _spec(material: dict) -> dict:
    """Strip a project-line material down to a reusable spec."""
    return {k: material.get(k) for k in _KEEP}


# ── Materials library (favorites) ────────────────────────────────────────────
def list_materials(q: str = "") -> list[dict[str, Any]]:
    mats = _read(MATERIALS_FILE, {"materials": []}).get("materials", [])
    if q:
        ql = q.lower()
        mats = [m for m in mats if ql in " ".join(
            str(m.get(k, "")) for k in ("name", "spec", "vendor", "category", "description")).lower()]
    return mats


def add_material(material: dict) -> dict[str, Any]:
    """Save a material to the library. Re-saving the same spec replaces it (no dupes)."""
    with _LOCK:
        mats = _read(MATERIALS_FILE, {"materials": []}).get("materials", [])
        m = _spec(material)
        key = (str(m.get("name", "")).lower(), str(m.get("spec", "")).lower(), str(m.get("vendor", "")).lower())
        mats = [x for x in mats
                if (str(x.get("name", "")).lower(), str(x.get("spec", "")).lower(), str(x.get("vendor", "")).lower()) != key]
        m["id"] = "mat-" + uuid.uuid4().hex[:6]
        m["saved_at"] = _now()
        mats.append(m)
        _write(MATERIALS_FILE, {"materials": mats})
        return m


def delete_material(mat_id: str) -> bool:
    with _LOCK:
        mats = _read(MATERIALS_FILE, {"materials": []}).get("materials", [])
        kept = [m for m in mats if m.get("id") != mat_id]
        _write(MATERIALS_FILE, {"materials": kept})
        return len(kept) != len(mats)


# ── Project templates ────────────────────────────────────────────────────────
def list_templates() -> list[dict[str, Any]]:
    return _read(TEMPLATES_FILE, {"templates": []}).get("templates", [])


def get_template(template_id: str) -> Optional[dict[str, Any]]:
    return next((t for t in list_templates() if t.get("id") == template_id), None)


def save_template(name: str, conditions: list[dict], materials: list[dict]) -> dict[str, Any]:
    with _LOCK:
        tpls = _read(TEMPLATES_FILE, {"templates": []}).get("templates", [])
        tpl = {
            "id": "tpl-" + uuid.uuid4().hex[:6],
            "name": (name or "").strip() or "Untitled template",
            "created_at": _now(),
            "conditions": conditions,
            "materials": [_spec(m) for m in materials],
        }
        tpls.append(tpl)
        _write(TEMPLATES_FILE, {"templates": tpls})
        return tpl


def delete_template(template_id: str) -> bool:
    with _LOCK:
        tpls = _read(TEMPLATES_FILE, {"templates": []}).get("templates", [])
        kept = [t for t in tpls if t.get("id") != template_id]
        _write(TEMPLATES_FILE, {"templates": kept})
        return len(kept) != len(tpls)


# ── Condition plays (save a whole condition: finish + supporting materials + waste) ──
# A "play" is the reusable essence of a canvas condition — the finish, its substrate,
# its appearance, and the FULL build-up (every supporting material WITH the estimator's
# own waste factors). NO project geometry, ids, or dollars. Apply it to any project to
# drop in a fully-specced condition; the estimator then measures it and sends it to the estimate.
_PLAY_COND_KEEP = ("finish_tag", "flooring_type", "substrate", "substrate_other",
                   "color", "fill", "hatch", "height_ft", "thickness_in",
                   "wood_spec", "install")
# Both lists are ALLOW-lists, which is what keeps a play family-less: `family_id`,
# `variant_of`, `variant_label`, `buildup_dropped` and the rows' `inherited`/`origin_key`
# are deliberately absent. A play is a recipe, not a lineage — applying one to another
# project must never point a fresh condition at a twin that lives somewhere else. Adding
# them here would be the bug, not the fix.
# build-up fields kept per supporting material — quantity params + waste only, never a
# price (the build-up is dollar-free by construction); `key`/`edits` are regenerated on apply.
_PLAY_BUILDUP_KEEP = ("item", "role", "unit", "basis", "waste_pct", "coverage",
                      "seam_factor", "surface_labor", "sundry", "src",
                      "product_key", "trowel", "coverage_min", "coverage_max", "grout", "sealant",
                      "waste_suggested", "roll_profile", "purchase_calculation")


def _play_buildup(buildup) -> list[dict]:
    out = []
    for r in (buildup or []):
        if not isinstance(r, dict):
            continue
        out.append({k: r.get(k) for k in _PLAY_BUILDUP_KEEP if r.get(k) is not None})
    return out


def list_plays(estimator: str | None = None) -> list[dict[str, Any]]:
    """All plays, or — when `estimator` is given — just that estimator's playbook
    (per-estimator learned selections)."""
    plays = _read(PLAYS_FILE, {"plays": []}).get("plays", [])
    if estimator:
        plays = [p for p in plays if (p.get("estimator") or "") == estimator]
    return plays


def play_for_flooring(estimator: str, flooring_type: str) -> Optional[dict[str, Any]]:
    """The estimator's most-recent saved play for a flooring type — their learned
    default for 'Populate typical'. None if they have no matching play. A standing-rule
    play (one with a `trigger`) is never a flooring type's default: it answers only
    when its trigger fires (doc_conditions.trigger_matches)."""
    if not estimator or not flooring_type:
        return None
    matches = [p for p in list_plays(estimator)
               if p.get("flooring_type") == flooring_type and not p.get("trigger")]
    return max(matches, key=lambda p: p.get("created_at", ""), default=None)


# A standing-rule play's metadata (playbook_seed.py): WHEN it applies, the estimator's words for
# it, and where each row came from. Kept across a re-save, so saving a condition over a
# rule play's name updates its rows without silently disarming the rule.
_PLAY_RULE_KEEP = ("trigger", "note", "seed", "sources")


def _clean_trigger(trigger) -> Optional[dict]:
    if not isinstance(trigger, dict) or not str(trigger.get("need") or "").strip():
        return None
    out: dict[str, Any] = {"need": str(trigger["need"]).strip()}
    for k in ("flooring_types", "labor_classes", "labor_classes_not", "substrates", "context_any", "context_none"):
        v = trigger.get(k)
        if isinstance(v, list):
            out[k] = [str(x) for x in v if isinstance(x, str)]
    for k in ("method", "label"):
        if isinstance(trigger.get(k), str) and trigger[k].strip():
            out[k] = trigger[k].strip()
    return out


def _new_play(name: str, cond: dict, estimator: str, rule: Optional[dict] = None) -> dict[str, Any]:
    play = {k: cond.get(k) for k in _PLAY_COND_KEEP if cond.get(k) is not None}
    play["buildup"] = _play_buildup(cond.get("buildup"))
    nm = (name or "").strip() or str(cond.get("finish_tag") or "").strip() or "Untitled play"
    play["id"] = "play-" + uuid.uuid4().hex[:6]
    play["name"] = nm
    play["estimator"] = estimator or ""
    play["created_at"] = _now()
    rule = rule or {}
    trig = _clean_trigger(rule.get("trigger"))
    if trig:
        play["trigger"] = trig
    for k in ("note", "seed"):
        if isinstance(rule.get(k), str) and rule[k].strip():
            play[k] = rule[k].strip()
    if isinstance(rule.get("sources"), list):
        play["sources"] = [str(x) for x in rule["sources"] if isinstance(x, str)]
    return play


def _same_play(p: dict, name: str, estimator: str) -> bool:
    return (str(p.get("name", "")).lower() == (name or "").strip().lower()
            and (p.get("estimator") or "") == (estimator or ""))


def save_play(name: str, condition: dict, estimator: str = "") -> dict[str, Any]:
    """Save a canvas condition (+ its supporting-materials build-up & waste) as a
    reusable play, attributed to the estimator. Re-saving the same name by the same
    estimator replaces it (each estimator keeps their own playbook) — keeping a
    standing rule's trigger, so a re-save never quietly turns a rule into a template."""
    with _LOCK:
        plays = _read(PLAYS_FILE, {"plays": []}).get("plays", [])
        cond = condition or {}
        nm = (name or "").strip() or str(cond.get("finish_tag") or "").strip() or "Untitled play"
        prior = next((p for p in plays if _same_play(p, nm, estimator)), None)
        rule = {k: prior[k] for k in _PLAY_RULE_KEEP if prior and k in prior}
        play = _new_play(nm, cond, estimator, rule)
        plays = [p for p in plays if not _same_play(p, nm, estimator)]
        plays.append(play)
        _write(PLAYS_FILE, {"plays": plays})
        return play


def delete_play(play_id: str, estimator: str | None = None) -> bool:
    """Delete a play; with `estimator`, only that estimator's own (a miss is False, like an unknown id)."""
    with _LOCK:
        plays = _read(PLAYS_FILE, {"plays": []}).get("plays", [])
        kept = [p for p in plays if not (p.get("id") == play_id
                                         and (estimator is None or (p.get("estimator") or "") == estimator))]
        _write(PLAYS_FILE, {"plays": kept})
        return len(kept) != len(plays)


# ── Stamp library (workspace-global reusable annotations — the tool-chest) ───
# A stamp is a named group of markup-like primitives with anchor-relative
# offsets that drops onto any sheet with a click (frontend lib/stamps.js).
# One JSON shared by the whole team (the condition-plays precedent). This
# sanitizer mirrors the frontend sanitizeStampLibrary contract exactly —
# "safe to dereference, key on, and instantiate": element-level defaulting
# stays the client's job, and unknown fields pass through so a valid library
# survives the save → load round-trip unchanged. Geometry only; never dollars.

def _sanitize_stamp_library(raw) -> dict:
    lib = raw if isinstance(raw, dict) else {}
    stamps, seen = [], set()
    for s in (lib.get("stamps") if isinstance(lib.get("stamps"), list) else []):
        if not (isinstance(s, dict) and isinstance(s.get("id"), str) and s["id"]
                and isinstance(s.get("name"), str) and s["name"].strip()):
            continue
        if s["id"] in seen:
            continue  # first-wins dedup — the palette keys rows on id
        seen.add(s["id"])
        els = s.get("elements") if isinstance(s.get("elements"), list) else []
        stamps.append({**s, "elements": [e for e in els if isinstance(e, dict)]})
    sets_out, seen_sets = [], set()
    for st in (lib.get("sets") if isinstance(lib.get("sets"), list) else []):
        if not (isinstance(st, dict) and isinstance(st.get("id"), str) and st["id"]):
            continue
        if st["id"] in seen_sets:
            continue
        seen_sets.add(st["id"])
        ids = st.get("stampIds") if isinstance(st.get("stampIds"), list) else []
        sets_out.append({**st,
                         "name": st["name"] if isinstance(st.get("name"), str) else "",
                         "stampIds": [i for i in ids if isinstance(i, str) and i]})
    return {**lib, "stamps": stamps, "sets": sets_out}


def load_stamp_library() -> dict[str, Any]:
    """The workspace stamp library — sanitized on read too, so a hand-edited
    file can't feed the palette a malformed record."""
    clean = _sanitize_stamp_library(_read(STAMPS_FILE, {"stamps": [], "sets": []}))
    if STAMPS_FILE.exists():
        clean["rev"] = clean.get("rev") if type(clean.get("rev")) is int else 0
    return clean


def save_stamp_library(lib: dict) -> dict[str, Any]:
    """Sanitize + persist the whole library (the client sends the full record);
    returns exactly what was written so the client can adopt it."""
    with _LOCK:
        current = load_stamp_library().get("rev", 0)
        base = lib.get("base_rev")
        if base is None and STAMPS_FILE.exists():
            raise HTTPException(status_code=428, detail={
                "error": "base_rev_required", "current_rev": current,
                "message": "Reload the stamp library before saving changes.",
            })
        if base is not None and (type(base) is not int or base < 0):
            raise HTTPException(status_code=400, detail="base_rev must be a nonnegative integer")
        if base is not None and base != current:
            raise HTTPException(status_code=409, detail={
                "error": "stale_base_rev", "base_rev": base, "current_rev": current,
                "message": "The stamp library changed in another tab. Reload it before saving changes.",
            })
        clean = _sanitize_stamp_library(lib)
        clean.pop("base_rev", None)
        clean["rev"] = current + 1
        _write(STAMPS_FILE, clean)
        return clean
