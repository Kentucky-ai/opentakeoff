"""Correction-capture flywheel (parser addendum §7).

Every human fix to an extracted ``FinishScheduleRow`` (wrong tag / manufacturer /
product / color / size) is a free labeled pair — the exact image→JSON signal the
tuning lane (§5.6) would otherwise pay a frontier model to draft and a human to
correct. Each fix appends to ``workspace/projects/{id}/corrections.jsonl``; over
time that file is BOTH a growing eval set and a LoRA tuning set, self-refreshing as
new manufacturers, products, and plan formats appear.

New log file only. It does not touch the extraction path, the parser flag, the 409
cost gate, or the spend caps (per the addendum, §7 just writes a new log file).
"""
from __future__ import annotations

from collab import workspace as shared_workspace

import json
from datetime import datetime, timezone
from typing import Any, Optional

import store

# Only fields that exist on a FinishScheduleRow are loggable (guards against a
# frontend typo silently filling the training set with junk field names).
_FIELDS = {"tag", "description", "manufacturer", "product", "color", "size", "location", "remarks"}


def _path(project_id: str):
    return store.PROJECTS_DIR / project_id / "corrections.jsonl"


def log_corrections(project_id: str, records: list[dict], *, model: str = "", actor: str = "") -> int:
    """Append human actions as labeled rows. Field fixes (action=corrected) skip no-op
    edits and unknown fields; confirm/reject verdicts are row-level (no field) and give
    the flywheel its positives — precision denominators the fix-only log lacked.
    Returns the count actually written. Never raises into the caller — observability
    must not break the edit UX."""
    p = _path(project_id)
    p.parent.mkdir(parents=True, exist_ok=True)
    ts = datetime.now(timezone.utc).isoformat()
    written = 0
    try:
        with shared_workspace.event_writer(p) as f:
            for r in records:
                field = str(r.get("field", "")).strip()
                action = str(r.get("action") or "corrected").strip()
                if action == "corrected":
                    if field not in _FIELDS:
                        continue
                    extracted = r.get("extracted_value")
                    corrected = r.get("corrected_value")
                    if str(extracted or "").strip() == str(corrected or "").strip():
                        continue  # not a real change — don't pollute the set
                elif action in ("confirmed", "rejected", "not_ours", "ours"):
                    # Row-level verdicts. confirm/reject = extraction quality;
                    # not_ours/ours = TRADE scope ("the parser extracted another
                    # trade's row") — genuine flywheel signal for scope precision.
                    field, extracted, corrected = "", None, None
                else:
                    continue  # unknown action — never log junk
                rec = {
                    "ts": ts,
                    "action": action,
                    "actor": str(r.get("actor") or actor or ""),
                    "source_sheet": str(r.get("source_sheet", "") or ""),
                    "page": r.get("page"),
                    "tag": str(r.get("tag", "") or ""),
                    "field": field,
                    "extracted_value": extracted,
                    "corrected_value": corrected,
                    "model": str(r.get("model") or model or ""),
                }
                f.write(json.dumps(rec, separators=(",", ":")) + "\n")
                written += 1
    except Exception:  # noqa: BLE001
        pass
    return written


def read_corrections(project_id: str) -> list[dict]:
    p = _path(project_id)
    if shared_workspace.enabled(): return shared_workspace.events(p)
    if not p.exists():
        return []
    out: list[dict] = []
    for line in p.read_text().splitlines():
        line = line.strip()
        if not line:
            continue
        try:
            out.append(json.loads(line))
        except Exception:  # noqa: BLE001
            pass
    return out


def corpus_stats() -> dict[str, Any]:
    """Roll every project's corrections.jsonl into one view — how much labeled
    signal we've accumulated, by field. This is the flywheel's fuel gauge and the
    seed of the eval/tuning corpus (§5.1 / §5.6)."""
    import collections
    total = 0
    by_field: dict[str, int] = collections.Counter()
    by_model: dict[str, int] = collections.Counter()
    projects = 0
    directories=[store.PROJECTS_DIR/row["id"] for row in store.list_projects()] if shared_workspace.enabled() else sorted(store.PROJECTS_DIR.glob("*/"))
    for d in directories:
        recs = read_corrections(d.name)
        if not recs:
            continue
        projects += 1
        total += len(recs)
        for r in recs:
            # verdict rows (confirmed/rejected) have no field — bucket by action so
            # the fuel gauge shows positives alongside the fixes
            by_field[r.get("field") or r.get("action", "?")] += 1
            by_model[r.get("model", "?")] += 1
    return {"total": total, "projects": projects,
            "by_field": dict(by_field), "by_model": dict(by_model)}


# Fields whose corrections generalize across projects (a manufacturer name reused on
# many sheets) rank ahead of project-specific ones. location/remarks are excluded as noise.
_GUIDANCE_RANK = {"manufacturer": 0, "product": 1, "tag": 2, "color": 3, "size": 4}


def correction_guidance(limit: int = 25) -> str:
    """The flywheel's FEEDBACK link: roll corpus-wide corrections into a compact block
    for the cached extraction prefix, so the model stops repeating fixes humans already
    made. Recurring (extracted→corrected) pairs rank first (a mistake seen twice is a
    pattern); manufacturer fixes rank ahead of project-specific product/color/size.
    Deterministic ordering keeps the prompt cache stable. Returns '' when nothing has
    been corrected yet — so this is a no-op until real usage generates signal.

    Framed as HINTS, not overrides: the model must still transcribe what the sheet says;
    these only nudge recognition of values a reviewer has corrected before."""
    import collections

    counter: collections.Counter = collections.Counter()
    display: dict = {}
    directories=[store.PROJECTS_DIR/row["id"] for row in store.list_projects()] if shared_workspace.enabled() else sorted(store.PROJECTS_DIR.glob("*/"))
    for d in directories:
        for r in read_corrections(d.name):
            field = str(r.get("field", ""))
            if field not in _GUIDANCE_RANK:      # skip location/remarks/unknown
                continue
            ext = str(r.get("extracted_value") or "").strip()
            cor = str(r.get("corrected_value") or "").strip()
            if not cor or ext.lower() == cor.lower():
                continue
            key = (field, ext.lower(), cor.lower())
            counter[key] += 1
            display.setdefault(key, (field, ext, cor))   # keep first-seen casing
    if not counter:
        return ""

    keys = sorted(counter, key=lambda k: (-counter[k], _GUIDANCE_RANK[k[0]], k[1], k[2]))
    lines = []
    for k in keys[:limit]:
        field, ext, cor = display[k]
        n = counter[k]
        lines.append(f'  - {field}: "{ext or "(blank)"}" -> "{cor}"' + (f"  (seen {n}x)" if n > 1 else ""))
    return (
        "KNOWN CORRECTIONS — human reviewers previously fixed these extractions on past "
        "plansets. When you encounter the SAME value in the SAME field, prefer the corrected "
        "form. These are recognition hints from real mistakes, NOT overrides: never force a "
        "corrected value onto a row where the sheet clearly states something else, and never "
        "invent a row to use one.\n" + "\n".join(lines)
    )


def _geom_path(project_id: str):
    return store.PROJECTS_DIR / project_id / "scan_seg_corrections.jsonl"


def log_geometry_correction(project_id: str, record: dict, *, actor: str = "") -> bool:
    """Append a human correction on a model-proposed scan segmentation polygon.

    Records proposed_verts_norm, corrected_verts_norm, vertices_moved, action
    (accepted | corrected | rejected), sheet_id, and model id into
    workspace/projects/{id}/scan_seg_corrections.jsonl. Never raises.
    """
    action = str(record.get("action") or "corrected").strip()
    if action not in ("accepted", "corrected", "rejected"):
        return False
    p = _geom_path(project_id)
    p.parent.mkdir(parents=True, exist_ok=True)
    rec = {
        "ts": datetime.now(timezone.utc).isoformat(),
        "action": action,
        "actor": str(record.get("actor") or actor or ""),
        "sheet_id": str(record.get("sheet_id") or ""),
        "shape_id": str(record.get("shape_id") or ""),
        "source": str(record.get("source") or "model-proposed"),
        "model": str(record.get("model") or "scan_seg_unet_v1"),
        "vertices_moved": int(record.get("vertices_moved") or 0),
        "proposed_verts_norm": record.get("proposed_verts_norm") or [],
        "corrected_verts_norm": record.get("corrected_verts_norm") or [],
    }
    try:
        with shared_workspace.event_writer(p) as f:
            f.write(json.dumps(rec, separators=(",", ":")) + "\n")
        return True
    except Exception:  # noqa: BLE001
        return False


def read_geometry_corrections(project_id: str) -> list[dict]:
    p = _geom_path(project_id)
    if shared_workspace.enabled():
        return shared_workspace.events(p)
    if not p.exists():
        return []
    out: list[dict] = []
    for line in p.read_text().splitlines():
        line = line.strip()
        if not line:
            continue
        try:
            out.append(json.loads(line))
        except Exception:  # noqa: BLE001
            pass
    return out
