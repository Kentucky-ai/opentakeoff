"""One-shot migration: position-based entity ids -> content-stable ids (v2).

Old models numbered entities by list position (``SI-lvt-1-0``); inserting a room
shifted every downstream id, orphaning the issue_desk overlay, provenance and any
estimator decision keyed by id. ``assemble`` now mints content-stable ids via
``pipeline._cid`` (a hash of the entity's natural key). This module rewrites an
already-saved model to those ids — recomputing each structural id from the
entity's own fields, then rewiring every foreign key in one pass — so existing
projects line up with what the next reparse will produce.

Run once over the live workspace:  ``python -m modules.estimator_guide.migrate --all``
"""
from __future__ import annotations

import argparse
from project_lock import project_write_lock

from modules.estimator_guide.model import WorksheetModel
from modules.estimator_guide.pipeline import _cid, _slug, _uniq


def _structural_id_map(model: WorksheetModel) -> dict[str, str]:
    """old_id -> new content-stable id for every structural entity (buildings,
    rooms, products, spec_lines, assemblies, scope_items). Recomputed in the same
    order, with the same shared collision set, that ``assemble`` uses — so a
    migrated id matches what a fresh parse of the same documents would assign."""
    used: set[str] = set()
    remap: dict[str, str] = {}

    for b in model.buildings:
        remap[b.id] = _uniq(_cid("BLDG", b.number or b.name), used)
    for r in model.rooms:
        remap[r.id] = _uniq(_cid("R", r.number or r.name), used)
    for p in model.products:
        remap[p.id] = _uniq(_cid("PROD", _slug(p.name), _slug(p.manufacturer)), used)
    for s in model.spec_lines:
        remap[s.id] = _uniq(_cid("SL", s.section, (s.text or "")[:80]), used)

    # Assembly natural key is its finish_tags, which the typed model doesn't keep;
    # recover them from the scope items that point at the assembly (the inverse of
    # the asm_by_tag wiring assemble builds).
    tags_by_assembly: dict[str, set[str]] = {}
    for si in model.scope_items:
        if si.assembly_ref and si.finish_tag:
            tags_by_assembly.setdefault(si.assembly_ref, set()).add(si.finish_tag)
    for a in model.assemblies:
        tags = sorted(tags_by_assembly.get(a.id, []))
        remap[a.id] = _uniq(_cid("AS", *tags) if tags else _cid("AS", a.id), used)

    for si in model.scope_items:
        remap[si.id] = _uniq(_cid("SI", si.finish_tag), used)
    return remap


def remap_ids_v2(model: WorksheetModel) -> WorksheetModel:
    """Rewrite structural ids to content-stable form and rewire every FK in place.
    Idempotent: re-running recomputes the same ids and the same (now content-keyed)
    FKs, so a second pass is a no-op."""
    m = _structural_id_map(model)
    g = m.get   # FK rewrite: remapped id -> new; anything else passes through

    # entity ids
    for b in model.buildings:
        b.id = g(b.id, b.id)
    for r in model.rooms:
        r.id = g(r.id, r.id)
        r.building_id = g(r.building_id, r.building_id)
    for p in model.products:
        p.id = g(p.id, p.id)
        p.spec_line_refs = [g(x, x) for x in p.spec_line_refs]
    for s in model.spec_lines:
        s.id = g(s.id, s.id)
    for a in model.assemblies:
        a.id = g(a.id, a.id)
        for layer in (*a.common_stack, *a.left_side, *a.right_side):
            if layer.product_ref:
                layer.product_ref = g(layer.product_ref, layer.product_ref)
    for si in model.scope_items:
        si.id = g(si.id, si.id)
        si.building_id = g(si.building_id, si.building_id)
        si.room_ids = [g(x, x) for x in si.room_ids]
        si.spec_line_refs = [g(x, x) for x in si.spec_line_refs]
        if si.product_ref:
            si.product_ref = g(si.product_ref, si.product_ref)
        if si.assembly_ref:
            si.assembly_ref = g(si.assembly_ref, si.assembly_ref)

    # cross-references into scope/spec from the issue lists (risk/rfi/compliance/flag
    # ids themselves are content-stabilised in a later phase; their *targets* move now)
    for rk in model.risks:
        rk.affects_scope = [g(x, x) for x in rk.affects_scope]
    for rfi in model.rfis:
        for key in ("scope_items", "spec_lines"):
            if key in (rfi.relates_to or {}):
                rfi.relates_to[key] = [g(x, x) for x in rfi.relates_to[key]]
    for c in model.compliance:
        c.scope_item = g(c.scope_item, c.scope_item)
    for fl in model.flags:
        fl.refs = [g(x, x) for x in fl.refs]
    for el in model.estimate_lines:
        el.scope_item_ref = g(el.scope_item_ref, el.scope_item_ref)

    # estimator decisions already on the audit trail (keyed by entity id)
    for d in model.audit.decisions:
        if d.get("id"):
            d["id"] = g(d["id"], d["id"])

    model.audit.version = max(2, model.audit.version)
    return model


def _overlay_to_decisions(issue_desk: dict) -> list[dict]:
    """Translate the stored issue_desk overlay into faithful `issue` decisions, so a
    reparse (which rebuilds issue_desk purely from decisions) reconstructs it exactly.
    The legacy `issue` audit records only kept {action, changed_to}, so the overlay
    dict itself is the source of truth for this one-time bridge."""
    out: list[dict] = []
    for iid, ov in (issue_desk or {}).items():
        ts = 0
        if ov.get("status") == "dismissed":
            out.append({"ts": f"migrate-{iid}-{ts}", "target": "issue", "id": iid,
                        "fields": {"action": "dismiss"}}); ts += 1
        elif ov.get("status"):
            out.append({"ts": f"migrate-{iid}-{ts}", "target": "issue", "id": iid,
                        "fields": {"action": "set_status", "status": ov["status"]}}); ts += 1
        if ov.get("text_override"):
            out.append({"ts": f"migrate-{iid}-{ts}", "target": "issue", "id": iid,
                        "fields": {"action": "edit_text", "text": ov["text_override"]}}); ts += 1
        for note in ov.get("notes", []) or []:
            out.append({"ts": f"migrate-{iid}-{ts}", "target": "issue", "id": iid,
                        "fields": {"action": "add_note", "note": note.get("text", ""),
                                   "by": note.get("by", ""), "at": note.get("at", "")}}); ts += 1
    return out


def seed_decisions(model: WorksheetModel) -> list[dict]:
    """The durable decision log for an existing model: its non-issue audit decisions
    (already id-remapped) plus issue decisions regenerated from the live overlay."""
    keep = [d for d in model.audit.decisions if d.get("target") != "issue"]
    return keep + _overlay_to_decisions(model.issue_desk)


def migrate_project(project_id: str) -> bool:
    """Load, remap, save one project's model. Returns False if it has no model.
    Also seeds the durable decisions.json (id-remapped audit trail + overlay → issue
    decisions) when it doesn't exist yet, so prior estimator intent enters the Phase-2
    store and survives the next reparse."""
    from modules.estimator_guide import pipeline

    with project_write_lock(project_id):
        model = pipeline.load_model(project_id)
        if model is None:
            return False
        remap_ids_v2(model)
        if not pipeline.decisions_path(project_id).exists():
            pipeline.save_decisions(project_id, seed_decisions(model))
        pipeline.save_model(project_id, model, by="system")
        return True


def main() -> None:
    import store

    ap = argparse.ArgumentParser(description="Migrate models to content-stable ids (v2).")
    ap.add_argument("--all", action="store_true", help="migrate every project in the workspace")
    ap.add_argument("project_ids", nargs="*", help="specific project ids to migrate")
    args = ap.parse_args()

    ids = [p["id"] for p in store.list_projects()] if args.all else args.project_ids
    if not ids:
        ap.error("pass --all or one or more project ids")
    for pid in ids:
        ok = migrate_project(pid)
        print(f"{'migrated' if ok else 'skipped (no model)'}: {pid}")


if __name__ == "__main__":
    main()
