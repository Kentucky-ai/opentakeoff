"""Closeout-outcome learning capture (Phase 5 foundation).

The moat: each time the FINAL parse runs, snapshot BOTH sides — what the estimator
concluded (conditions, takeoffs, RFIs) AND the reasoning behind it (the durable decision
trail) — paired against the parser's raw extraction, plus which sheets the estimator
actually pulled up and drew on. Over time these pairs are the training signal that tunes
the parser toward a senior estimator.

This module only CAPTURES + persists the pairs (no training here). One JSON per snapshot
under workspace/projects/{id}/parse_snapshots/. Geometry/labels/decisions only — no dollars.
"""
from __future__ import annotations

from collab import workspace as shared_workspace

import json
from datetime import datetime, timezone

from config import PROJECTS_DIR


def _ft(ft) -> str:
    return getattr(ft, "value", ft) or "unknown"


def _enum(v):
    return getattr(v, "value", v)


def capture_snapshot(project_id: str, model=None, kind: str = "final_parse") -> dict | None:
    """Write a paired (estimator output + reasoning) vs (parser extraction) snapshot.
    Returns a short summary, or None if there's no model to capture."""
    from modules.estimator_guide import pipeline

    if model is None:
        model = pipeline.load_model(project_id)
    if model is None:
        return None

    raw = pipeline.load_raw(project_id) or {}          # parser's extraction (pre-decisions)

    ann: dict = {}
    from collab.config import read_enabled

    ann_path = PROJECTS_DIR / project_id / "takeoff_canvas" / "annotations.json"
    if read_enabled(project_id):
        from collab.projection import annotations

        ann = annotations(project_id) or {}
    elif ann_path.exists():
        try:
            ann = json.loads(ann_path.read_text())
        except (ValueError, OSError):
            ann = {}

    # The estimator's answer (the human conclusion) + the reasoning behind it.
    estimator = {
        "conditions": [{
            "finish_tag": si.finish_tag,
            "flooring_type": _ft(si.flooring_type),
            "substrate": getattr(si.measure, "substrate", "") or "",
            "area_sf": getattr(si.measure, "area_sf", None),
            "measure_source": getattr(si.measure, "source", ""),
            # Provenance — which document/sheet the row's assumption traces to. Half the
            # label for a training pair: the answer without its evidence teaches guessing.
            "source_sheet": getattr(si, "source_sheet", "") or "",
            "source_page": getattr(si, "source_page", None),
            "source_file": getattr(si, "source_file", "") or "",
            "excluded": bool(getattr(si, "excluded", False)),
            "exclude_reason": getattr(si, "exclude_reason", "") or "",
            "reviewed": bool(getattr(si, "reviewed", False)),
        } for si in model.scope_items],
        "rfis": [{
            "title": r.title,
            "rationale": getattr(r, "rationale", ""),
            "status": _enum(getattr(r, "status", "")),
            "answer": getattr(r, "answer", "") or "",
            "source": getattr(r, "source", ""),
        } for r in model.rfis],
        # The "why" — every estimator edit/decision is durable reasoning signal.
        "reasoning": list(getattr(model.audit, "decisions", []) or []),
    }

    # The parser's answer (raw extraction, before the estimator's decisions projected).
    parser = {
        "scope_items": raw.get("scope_items", []),
        "rooms": raw.get("rooms", []),
        "products": raw.get("products", []),
        "finish_schedule": raw.get("finish_schedule", []),
    }

    # Attention signal — which sheets the estimator pulled up / drew on.
    shapes = ann.get("shapes", []) or []
    attention = {
        "open_tabs": ann.get("sheet_tabs", []) or ann.get("sheet_group", []),
        "sheets_drawn_on": sorted({s.get("sheet_id") for s in shapes if s.get("sheet_id")}),
        "shape_count": len(shapes),
    }

    snap = {
        "kind": kind,
        "ts": datetime.now(timezone.utc).isoformat(),
        "project_id": project_id,
        "estimator": estimator,
        "parser": parser,
        "attention": attention,
    }
    out_dir = PROJECTS_DIR / project_id / "parse_snapshots"
    out_dir.mkdir(parents=True, exist_ok=True)
    stamp = snap["ts"].replace(":", "").replace("-", "").replace(".", "")[:15]
    shared_workspace.write_bytes(out_dir / f"{stamp}.json", json.dumps(snap, indent=2, default=str).encode())
    return {
        "kind": kind, "ts": snap["ts"],
        "conditions": len(estimator["conditions"]),
        "rfis": len(estimator["rfis"]),
        "decisions": len(estimator["reasoning"]),
        "sheets_drawn_on": len(attention["sheets_drawn_on"]),
    }


def list_snapshots(project_id: str) -> list[dict]:
    """Snapshot summaries for a project (newest first) — the audit/export surface."""
    out_dir = PROJECTS_DIR / project_id / "parse_snapshots"
    if shared_workspace.enabled(): shared_workspace.hydrate(out_dir)
    if not out_dir.exists():
        return []
    rows = []
    for f in sorted(out_dir.glob("*.json"), reverse=True):
        try:
            s = json.loads(f.read_text())
        except (ValueError, OSError):
            continue
        rows.append({
            "file": f.name, "ts": s.get("ts"), "kind": s.get("kind"),
            "conditions": len((s.get("estimator") or {}).get("conditions", [])),
            "rfis": len((s.get("estimator") or {}).get("rfis", [])),
            "decisions": len((s.get("estimator") or {}).get("reasoning", [])),
        })
    return rows
