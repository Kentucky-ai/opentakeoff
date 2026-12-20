"""Named bid snapshots and line-level provenance for the Estimate inspector.

Provenance is read, never inferred: who drew a line's shapes comes from the change log's attributed create of each
shape (collaboration storage), who accepted an AI draft from the change that set it reviewed, a line review from the
estimate's review stamps, the sheet and its revision from the shapes and the addenda lineage. Work from before the log
existed (imported projects, file-mode projects) says "unknown (before tracking)" instead of a name.
"""
from __future__ import annotations

from fastapi import APIRouter, Body, Depends, HTTPException, Request
from starlette.concurrency import run_in_threadpool

import bid_snapshots
import store
from deps import acting_name, current_user, require_auth
from project_access import can_access

router = APIRouter(prefix="/api/projects/{project_id}", dependencies=[Depends(require_auth)])


def _project(project_id, request, need):
    if not store.is_safe_id(project_id) or store.get_project(project_id) is None:
        raise HTTPException(404, "project not found")
    user = current_user(request)
    if not can_access(project_id, user, need):
        raise HTTPException(403, "You don't have access to this project.")
    return user


# ── snapshots ──────────────────────────────────────────────────────────────────────────────────────────────────────

@router.get("/bid-snapshots")
def list_snapshots(project_id: str, request: Request) -> dict:
    _project(project_id, request, "read")
    return {"snapshots": bid_snapshots.listing(project_id)}


@router.post("/bid-snapshots")
def save_snapshot(project_id: str, request: Request, body: dict = Body(...)) -> dict:
    user = _project(project_id, request, "edit")
    if user.get("role") in ("agent", "service", "system"):
        raise HTTPException(403, "a person saves bid snapshots")
    from collab import identity
    return bid_snapshots.save(project_id, (body or {}).get("name"), actor=acting_name(user), actor_id=identity.user_id(user))


@router.delete("/bid-snapshots/{snapshot_id}")
def delete_snapshot(project_id: str, snapshot_id: str, request: Request) -> dict:
    """A person removes a snapshot they saved, or the project lead removes any hand-saved one; the deletion is an
    attributed operation (activity feed, history) in collaboration storage, so a saved bid never vanishes unseen."""
    user = _project(project_id, request, "edit")
    if user.get("role") in ("agent", "service", "system"):
        raise HTTPException(403, "a person deletes bid snapshots")
    from collab import config, context, identity
    value = bid_snapshots.read(project_id, snapshot_id)
    # Snapshots saved before the creator's id was recorded match by the name they were saved under.
    mine = value.get("created_by_id") == identity.user_id(user) if value.get("created_by_id") else (
        bool(value.get("created_by")) and value.get("created_by") == acting_name(user))
    if not mine and not can_access(project_id, user, "manage"):
        raise HTTPException(403, "Only the person who saved this snapshot or the project lead can delete it.")
    if value.get("auto"):
        return bid_snapshots.delete(project_id, snapshot_id)   # refused: part of the bid record
    if config.enabled():
        import db
        from collab.team_gate import team
        apply_ops = team("engine").apply_ops
        from project_lock import project_write_lock
        totals = (value.get("priced") or {}).get("totals") or {}
        record = {"snapshot_id": snapshot_id, "name": value.get("name") or "", "created_by": value.get("created_by") or "",
                  "created_at": value.get("created_at"), "bid_total": totals.get("bid_total")}
        with project_write_lock(project_id), db.read_connection():
            apply_ops(project_id, [{"kind": "bid_snapshot_deletion", "id": snapshot_id, "op": "create", "fields": record}],
                      actor=context.actor(), base_seq=None)
    return bid_snapshots.delete(project_id, snapshot_id)


# ── provenance ─────────────────────────────────────────────────────────────────────────────────────────────────────

UNKNOWN = "unknown (before tracking)"


def _person(row):
    from collab.team_gate import team
    describe = team("describe")
    if row["actor"].startswith("system:import") or row["actor_kind"] == "system":
        return None
    return {"name": describe.actor_label(row), "user_id": row.get("on_behalf_of_id") or row.get("actor_id") or "",
            "actor_kind": row["actor_kind"], "at": row["ts"].isoformat()}


def _drawn_by(shape):
    """Who saved the shape first, as the canvas save stamped it (main._stamp_drawn_by), where the team change log has no
    record of it (no team workspace on this computer); None for a shape saved before the stamp (unknown)."""
    d = shape.get("drawn_by")
    if not isinstance(d, dict) or not str(d.get("name") or "").strip():
        return None
    kind = d.get("actor_kind") if d.get("actor_kind") in ("user", "agent") else "user"
    return {"name": str(d["name"]).strip(), "user_id": str(d.get("user_id") or ""), "actor_kind": kind, "at": str(d.get("at") or "")}


def _log(project_id, shape_ids, addon_ids):
    """(authors, accepters, addon authors) from the change log; empty without collaboration storage."""
    from collab import config
    if not config.enabled() or not (shape_ids or addon_ids):
        return {}, {}, {}
    import db
    with db.read_connection() as conn:
        created = conn.execute("""select distinct on (kind, entity_id) kind, entity_id, seq, ts, actor, actor_kind, on_behalf_of, actor_id, on_behalf_of_id
            from change_log where project_id=%s and op='create' and ((kind='shape' and entity_id=any(%s)) or (kind='addon' and entity_id=any(%s)))
            order by kind, entity_id, seq""", (project_id, list(shape_ids), list(addon_ids))).fetchall()
        accepted = conn.execute("""select distinct on (entity_id) entity_id, seq, ts, actor, actor_kind, on_behalf_of, actor_id, on_behalf_of_id
            from change_log where project_id=%s and kind='shape' and op='update' and entity_id=any(%s)
              and (after->'origin'->>'reviewed'='true' or after->>'origin.reviewed'='true')
            order by entity_id, seq desc""", (project_id, list(shape_ids))).fetchall()
    authors = {row["entity_id"]: row for row in created if row["kind"] == "shape"}
    addons = {row["entity_id"]: row for row in created if row["kind"] == "addon"}
    return authors, {row["entity_id"]: row for row in accepted}, addons


def provenance(project_id: str) -> dict:
    import bid_freeze
    import main
    from collab import sheets as catchup
    from modules.estimator_guide import pipeline
    from modules.estimator_guide.extract_merge import level_base_tag, norm_tag
    import addenda as addenda_mod

    model = pipeline.load_model(project_id)
    if model is None:
        return {"lines": {}, "tracking": False}
    priced = bid_freeze.priced_for(project_id, live=True, model=model)
    ann = main._read_annotations(project_id) if main._annotations_exist(project_id) else {}
    scopes = {si.id: si for si in model.scope_items}
    by_tag = {norm_tag(si.finish_tag): si.id for si in model.scope_items if si.finish_tag}
    condition_scope = {}
    for condition in ann.get("conditions") or []:
        if not isinstance(condition, dict):
            continue
        sid = condition.get("scope_item_id") if condition.get("scope_item_id") in scopes else by_tag.get(norm_tag(condition.get("finish_tag"))) or (
            by_tag.get(norm_tag(level_base_tag(condition.get("finish_tag")))) if level_base_tag(condition.get("finish_tag")) else None)
        if sid:
            condition_scope[condition.get("id")] = sid
    shapes_by_scope: dict[str, list[dict]] = {}
    for shape in ann.get("shapes") or []:
        if isinstance(shape, dict) and condition_scope.get(shape.get("condition_id")):
            shapes_by_scope.setdefault(condition_scope[shape["condition_id"]], []).append(shape)
    addon_ids = {line.get("addon_id") for line in priced.get("lines") or [] if line.get("addon_id")}
    shape_ids = {shape["id"] for shapes in shapes_by_scope.values() for shape in shapes if shape.get("id")}
    authors, accepters, addon_authors = _log(project_id, shape_ids, addon_ids)
    from collab import config
    tracking = config.enabled()
    record = store.get_project(project_id) or {}
    lineage = addenda_mod.lineage(record)
    labels: dict[str, str] = {}

    def label(sheet):
        if sheet not in labels:
            labels[sheet] = catchup.sheet_label(project_id, sheet)
        return labels[sheet]

    out = {}
    for line in priced.get("lines") or []:
        lid = line.get("id")
        if not lid:
            continue
        review = line.get("review") or None
        reviewed = {"by": review.get("by") or "", "at": review.get("at"), "current": bool(review.get("current"))} if isinstance(review, dict) else None
        if line.get("addon"):
            row = addon_authors.get(line.get("addon_id"))
            who = _person(row) if row else None
            lump = str(line.get("unit") or "").lower() in ("ls", "lump sum")
            out[lid] = {"source": "allowance" if lump else "typed", "source_label": "Allowance or plug (a typed lump sum)" if lump else "Typed in the estimate",
                        "measured_by": [], "added_by": who, "added_unknown": who is None, "accepted": [], "reviewed": reviewed,
                        "sheets": [], "unknown": 0 if who else 1, "tracking": tracking}
            continue
        si = scopes.get(line.get("scope_item_ref"))
        shapes = shapes_by_scope.get(si.id, []) if si else []
        people: dict[str, dict] = {}
        unknown, ai_draft, ai_total, accepted = 0, 0, 0, {}
        sheets: dict[str, dict] = {}
        for shape in shapes:
            origin = shape.get("origin") if isinstance(shape.get("origin"), dict) else {}
            ai = str(origin.get("actor") or "").startswith("agent") or (origin.get("method") or "").startswith("mcp_agent")
            if ai:
                ai_total += 1
                if origin.get("reviewed") is False:
                    ai_draft += 1
                elif origin.get("reviewed") is True:
                    who = _person(accepters[shape["id"]]) if shape["id"] in accepters else None
                    key = (who or {}).get("user_id") or (who or {}).get("name") or UNKNOWN
                    entry = accepted.setdefault(key, {"name": (who or {}).get("name") or UNKNOWN, "user_id": (who or {}).get("user_id", ""),
                                                      "count": 0, "at": None, "unknown": who is None})
                    entry["count"] += 1
                    stamp = (who or {}).get("at") or origin.get("accepted_ts")
                    entry["at"] = max(filter(None, [entry["at"], stamp]), default=None)
            row = authors.get(shape["id"])
            who = _person(row) if row else _drawn_by(shape)
            if who is None:
                unknown += 1
            else:
                key = who["user_id"] or who["name"]
                person = people.setdefault(key, {**who, "count": 0, "ai": who["actor_kind"] == "agent"})
                person["count"] += 1
                person["at"] = max(person["at"], who["at"])
            sheet = shape.get("sheet_id")
            if sheet:
                node = lineage.get(sheet) or {}
                entry = sheets.setdefault(sheet, {"sheet_id": sheet, "label": label(sheet), "count": 0,
                                                  "revision": node.get("addendum_label") or ("Bid set" if node.get("superseded_by") else ""),
                                                  "superseded": bool(node.get("superseded_by")),
                                                  "superseded_in": node.get("superseded_in") or ""})
                entry["count"] += 1
        measure = (si.measure.source if si and si.measure else "") or ""
        if line.get("qty_override"):
            source, text = "plug", "Quantity typed in the estimate (overrides the takeoff)"
        elif measure == "manual":
            # the number the line carries was typed into the takeoff, not summed from the drawn areas below
            source, text = "plug", "Quantity typed in the takeoff, not summed from the canvas" + (" (the drawn areas below are context)" if shapes else "")
        elif shapes and ai_draft == len(shapes):
            source, text = "ai_draft", "AI draft — not accepted on the canvas yet"
        elif shapes and ai_total and ai_draft:
            source, text = "mixed", f"Measured on the canvas — {ai_draft} of {len(shapes)} areas are AI drafts not accepted yet"
        elif shapes and ai_total:
            source, text = "ai_accepted", "AI-drawn, accepted by a person on the canvas"
        elif shapes:
            source, text = "human", "Measured by hand on the canvas"
        elif measure in ("canvas", "takeoff"):
            source, text = "unknown", "Measured on the canvas; those areas are no longer there"
        elif measure in ("manual",):
            source, text = "plug", "Quantity typed in (no drawing behind it)"
        elif measure:
            source, text = "imported", f"Read from the documents ({measure})"
        else:
            source, text = "imported", "Read from the documents"
        out[lid] = {"source": source, "source_label": text, "measured_by": sorted(people.values(), key=lambda item: -item["count"]),
                    "unknown": unknown, "accepted": sorted(accepted.values(), key=lambda item: -item["count"]), "reviewed": reviewed,
                    "sheets": sorted(sheets.values(), key=lambda item: -item["count"])[:6], "shapes": len(shapes), "ai_drafts": ai_draft,
                    "tracking": tracking}
    return {"lines": out, "tracking": tracking}


@router.get("/estimate/provenance")
async def estimate_provenance(project_id: str, request: Request) -> dict:
    await run_in_threadpool(_project, project_id, request, "read")
    return await run_in_threadpool(provenance, project_id)
