"""Keep, delete or dismiss the takeoff shapes a person names, on the server, as ONE approval card (propose_shape_review).

Live 2026-11-06 (new-user run D, DeepSeek):
  * "Remove that A110 WT-1 run so WT-1 is only the elevation face" was answered "I can't take that one off: the run is
    accepted, select it and delete it". correct_accepted_shapes only reshapes a kept shape and withdraw_proposal only
    takes back a pencil, so nothing could carry out the person's own explicit request.
  * "Keep the A610 faces": the pencil WT-1 / WT-2 elevation faces on a sheet the canvas did not have open stayed pencil;
    the Keep was the person's click on a canvas that was not there.

Here the assistant names the shapes and the card lists every one (condition, sheet, SF / LF, label) with the condition
totals before -> after. Nothing changes until the person approves the card; that approval, from a seat that can edit
the project, IS the authorization (no separate 24-hour manager grant: correct_accepted_shapes's grant is for the
assistant's own fixes, this is the person's own request). The same action runs directly for the person (the chat's
Keep chip when no canvas is open). Every run is journaled with what it changed and can be undone exactly once.

  keep     pending suggestions become kept (origin.reviewed true, accepted_ts), as the canvas's Keep does
  delete   kept shapes are removed (their own cut-outs with them); a removal tombstone stops a stale canvas tab from
           saving them back
  dismiss  kept suggestions go back to pencil (origin.reviewed false) for the person to look at again

The changed conditions are sent to the estimate in the same step (a submitted bid keeps its numbers: the takeoff is
changed, the estimate waits for Save to estimate).
"""
from __future__ import annotations

import copy
import uuid
from datetime import datetime, timezone

from fastapi import HTTPException

OPS = ("keep", "delete", "dismiss")
JOURNAL = "_shape_review_journal"     # private: a browser save never writes it (main._write_annotations)
TOMBS = "removed_shapes"              # server-owned: what a person removed here stays removed
MAX_SHAPES = 200
EDIT_ROLES = ("estimator", "lead", "precon_manager")


def inputs(body: dict) -> dict:
    op = body.get("op")
    if op not in OPS:
        raise HTTPException(422, "op is keep, delete or dismiss")
    ids = body.get("shape_ids")
    if not isinstance(ids, list) or not ids or not all(isinstance(i, str) and i for i in ids):
        raise HTTPException(422, "shape_ids lists the shapes the person named (get_annotations), or name sheets / finish_tags")
    if len(set(ids)) > MAX_SHAPES:
        raise HTTPException(422, f"at most {MAX_SHAPES} shapes on one card")
    return {"op": op, "shape_ids": sorted(set(ids)), "reason": " ".join(str(body.get("reason") or "").split())[:300]}


def _pending(s: dict) -> bool:
    return (s.get("origin") or {}).get("reviewed") is False


def _qty(s: dict, ruled: dict | None = None) -> tuple:
    c = s.get("computed") or (ruled or {}).get(s.get("id")) or {}
    role = s.get("measure_role") or "floor_area"
    if role == "count":
        return 1, "EA"
    for key, unit in (("wall_sf_net", "SF"), ("wall_sf", "SF")) if role == "surface_area" else ():
        if isinstance(c.get(key), (int, float)) and c[key] > 0:
            return round(c[key], 2), unit
    if role != "linear" and isinstance(c.get("area_sf"), (int, float)) and c["area_sf"] > 0:
        return round(c["area_sf"], 2) * (-1 if role == "deduct" else 1), "SF"
    if isinstance(c.get("perimeter_lf"), (int, float)) and c["perimeter_lf"] > 0:
        return round(c["perimeter_lf"], 2), "LF"
    return None, ""


def sheet_labels(project_id: str, ann: dict) -> dict:
    """sheet_id -> the sheet's number ("A610"), else its stored label, else the id."""
    out = {}
    try:
        import main
        out.update(main._sheet_numbers_by_key(project_id))
    except Exception:   # noqa: BLE001 - the stored labels / ids still name the sheet
        pass
    for x in ann.get("sheets") or []:
        if isinstance(x, dict) and x.get("sheet_id"):
            sid = str(x["sheet_id"])
            label = str(x.get("sheet_number") or x.get("label") or x.get("name") or "")
            out[sid] = out.get(sid) or out.get(sid.split("#")[0]) or label
    return out


def resolve(project_id: str, ann: dict, body: dict) -> list[str]:
    """The shape ids a request names: shape_ids as given, or every shape on the named sheets (number or id) of the named
    finish tags that the op applies to (pending for keep, kept for delete / dismiss)."""
    if body.get("shape_ids"):
        return body["shape_ids"]
    sheets = {str(x).strip().upper() for x in body.get("sheets") or [] if str(x).strip()}
    tags = {"".join(ch for ch in str(t).upper() if ch.isalnum()) for t in body.get("finish_tags") or [] if str(t).strip()}
    if not sheets and not tags:
        return []
    labels = sheet_labels(project_id, ann)
    conds = {c.get("id"): c for c in ann.get("conditions") or [] if isinstance(c, dict)}
    want_pending = body.get("op") == "keep"
    out = []
    for s in ann.get("shapes") or []:
        if not isinstance(s, dict) or _pending(s) != want_pending:
            continue
        sid = str(s.get("sheet_id") or "")
        if sheets and not ({sid.upper(), str(labels.get(sid) or "").upper()} & sheets):
            continue
        tag = (conds.get(s.get("condition_id")) or {}).get("finish_tag") or ""
        if tags and "".join(ch for ch in tag.upper() if ch.isalnum()) not in tags:
            continue
        out.append(s["id"])
    return out


def _plan(project_id: str, ann: dict, args: dict) -> tuple[list, list, list]:
    """(the shapes the op changes, the cut-outs that go with a deleted shape, problems)."""
    by_id = {s.get("id"): s for s in ann.get("shapes") or [] if isinstance(s, dict)}
    sealed = {a.get("shape_id") for a in ann.get("approvals") or [] if a.get("actor") == "estimator"}
    op, chosen, problems = args["op"], [], []
    for sid in args["shape_ids"]:
        s = by_id.get(sid)
        if s is None:
            problems.append(f"{sid}: no such shape (get_annotations for the current ids)")
        elif op == "keep" and not _pending(s):
            problems.append(f"{sid}: already kept")
        elif op != "keep" and _pending(s):
            problems.append(f"{sid}: still a suggestion; withdraw_proposal (yours) or keep it first")
        elif op != "keep" and sid in sealed:
            problems.append(f"{sid}: carries an estimator's approval seal; the person removes the seal first")
        elif op == "dismiss" and not (s.get("origin") or {}).get("method"):
            problems.append(f"{sid}: drawn by hand, never a suggestion; delete it instead")
        else:
            chosen.append(s)
    ids = {s["id"] for s in chosen}
    cuts = [s for s in by_id.values() if op == "delete" and s.get("cuts_shape_id") in ids and s["id"] not in ids]
    return chosen, cuts, problems


def _ruled(project_id: str, ann: dict, ids: list) -> dict:
    """{shape id: quantities} from the shared canvas ruler (agent_runtime.quantity_evidence, what verify_takeoff reads)
    for shapes with no stored quantities: an agent's pencil is not measured until a canvas opens it, and the approval
    card showed "—" for it (found driving the MCP server, 2026-11-20). Best effort: a shape the ruler cannot measure
    stays without a quantity."""
    if not ids:
        return {}
    try:
        from agent_runtime.quantity_evidence import check
        out = check(project_id, ann, shape_ids=list(ids), limit=len(ids))
    except Exception:  # noqa: BLE001 - the card still lists the shape
        return {}
    return {r["shape_id"]: r["quantities"] for r in out.get("shape_checks") or []
            if r.get("status") == "passed" and isinstance(r.get("quantities"), dict)}


def _totals(ann: dict, conds: dict, drop: set, flip: dict, ruled: dict | None = None) -> dict:
    """{tag: {unit: kept qty}} with the shapes in `drop` gone and `flip` {id: now pending?} applied."""
    out: dict = {}
    for s in ann.get("shapes") or []:
        if not isinstance(s, dict) or s.get("id") in drop:
            continue
        pending = flip.get(s["id"], _pending(s))
        if pending:
            continue
        q, unit = _qty(s, ruled)
        if q is None:
            continue
        tag = (conds.get(s.get("condition_id")) or {}).get("finish_tag") or "Unassigned"
        out.setdefault(tag, {}).setdefault(unit, 0.0)
        out[tag][unit] += q
    return out


def preview(project_id: str, args: dict, check: bool = True) -> tuple[dict, str]:
    import main
    from agent_runtime.receipts import digest
    ann = main._read_annotations(project_id)
    chosen, cuts, problems = _plan(project_id, ann, args)
    if problems and check:
        raise HTTPException(422, {"code": "shape_review_refused", "problems": problems, "message": (
            "Nothing was proposed: " + " | ".join(problems[:20]))})
    conds = {c.get("id"): c for c in ann.get("conditions") or [] if isinstance(c, dict)}
    labels = sheet_labels(project_id, ann)
    op = args["op"]
    ruled = _ruled(project_id, ann, [s["id"] for s in [*chosen, *cuts] if _qty(s)[0] is None])
    rows = []
    for s in [*chosen, *cuts]:
        q, unit = _qty(s, ruled)
        rows.append({"shape_id": s["id"], "finish_tag": (conds.get(s.get("condition_id")) or {}).get("finish_tag") or "Unassigned",
                     "sheet": labels.get(str(s.get("sheet_id"))) or s.get("sheet_id"), "qty": q, "unit": unit,
                     "label": s.get("label") or (s.get("origin") or {}).get("room_number") or "",
                     **({"cut_out_of": s["cuts_shape_id"]} if s in cuts else {})})
    ids = {s["id"] for s in chosen} | {s["id"] for s in cuts}
    before = _totals(ann, conds, set(), {}, ruled)
    after = _totals(ann, conds, ids if op == "delete" else set(),
                    {i: op == "dismiss" for i in ids} if op != "delete" else {}, ruled)
    touched = sorted({r["finish_tag"] for r in rows})
    title = {"keep": "Keep", "delete": "Delete", "dismiss": "Send back to suggestions"}[op]
    view = {"title": f"{title} {len(rows)} shape{'s' if len(rows) != 1 else ''}", "op": op, "rows": rows,
            "totals": [{"finish_tag": t, "unit": u, "from": round(before.get(t, {}).get(u, 0.0), 2),
                        "to": round(after.get(t, {}).get(u, 0.0), 2)}
                       for t in touched for u in sorted(set(before.get(t, {})) | set(after.get(t, {})))],
            "reason": args.get("reason") or "",
            **({"problems": problems} if problems else {}),
            "warning": {"keep": "Kept shapes go into the estimate now.",
                        "delete": "The shapes are removed from the takeoff and the estimate.",
                        "dismiss": "The shapes become suggestions again and leave the estimate until kept."}[op]
                       + " Undo puts them back exactly."}
    deps = digest({"op": op, "shapes": sorted([*chosen, *cuts], key=lambda x: x["id"])})
    return view, deps


def _require_editor(request) -> dict:
    from deps import current_user
    user = current_user(request)
    if user.get("role") == "agent":
        # only an approval the person decided carries the assistant here (protected_actions.perform sets it)
        from collab.context import HUMAN_APPROVED
        if HUMAN_APPROVED.get() == request.path_params.get("project_id"):
            return user
    if user.get("role") not in EDIT_ROLES:
        raise HTTPException(403, "Only a signed-in seat that can edit this project can keep or remove its takeoff")
    return user


def _send(project_id: str, request, cond_ids: set) -> str:
    """The changed conditions into the estimate, stamped as sent (canvas_fingerprint). "" when sent, else why not."""
    import main
    from canvas_fingerprint import condition_fingerprint
    ann = main._read_annotations(project_id)
    shapes = ann.get("shapes") or []
    fps = {c["id"]: condition_fingerprint(c, shapes) for c in ann.get("conditions") or []
           if isinstance(c, dict) and c.get("id") in cond_ids}
    try:
        main._commit_annotations(project_id, request, fps, {})
    except HTTPException as e:
        if e.status_code == 423:
            return "Submitted bid: the takeoff changed; the estimate keeps its numbers until Save to estimate."
        why = e.detail.get("message") if isinstance(e.detail, dict) else e.detail
        return f"The takeoff changed; sending it to the estimate was refused ({why}). Send it from the canvas."
    return ""


def run(project_id: str, request, args: dict) -> dict:
    """The approved (or the person's own) request, applied in one write, journaled for Undo, sent to the estimate."""
    import main
    from project_lock import project_write_lock
    user = _require_editor(request)
    now = datetime.now(timezone.utc).isoformat()
    with project_write_lock(project_id):
        with main._ANN_LOCK:
            ann = main._read_annotations(project_id)
            chosen, cuts, _ = _plan(project_id, ann, args)
            view, _ = preview(project_id, args)          # refuses the whole request on any problem
            ids = {s["id"] for s in chosen} | {s["id"] for s in cuts}
            before = [copy.deepcopy(s) for s in ann.get("shapes") or [] if s.get("id") in ids]
            op = args["op"]
            # Kept with no canvas open, a pencil shape has no measured quantity (the canvas measures what it draws): the
            # estimate then counted it as zero (QA). The shared ruler measures it here, as the canvas would; a shape it
            # cannot measure (no scale on its sheet) is kept and named, and the estimate refuses it until it is measured.
            ruled = _ruled(project_id, ann, [s["id"] for s in chosen if not s.get("computed")]) if op == "keep" else {}
            unmeasured = [s["id"] for s in chosen if op == "keep" and not s.get("computed") and s["id"] not in ruled
                          and (s.get("measure_role") or "floor_area") != "count"]
            if op == "delete":
                ann["shapes"] = [s for s in ann.get("shapes") or [] if s.get("id") not in ids]
                ann[TOMBS] = [*(ann.get(TOMBS) or []),
                              *({"shape_id": i, "removed_ts": now, "by": user.get("name") or ""} for i in sorted(ids))][-2000:]
            else:
                for s in ann.get("shapes") or []:
                    if s.get("id") in ids:
                        o = dict(s.get("origin") or {})
                        o["reviewed"] = op == "keep"
                        if op == "keep":
                            o["accepted_ts"] = now
                            if not s.get("computed") and s.get("id") in ruled:
                                s["computed"] = dict(ruled[s["id"]])
                        else:
                            o.pop("accepted_ts", None)
                            o["dismissed_ts"] = now
                        s["origin"] = o
            entry = {"id": "undo_" + uuid.uuid4().hex[:16], "op": op, "ts": now,
                     "by": user.get("on_behalf_of") or user.get("name") or "",
                     "authorized": "the person's click (their approval card or Keep)",
                     "reason": args.get("reason") or "", "shapes": before, "undone": False}
            ann[JOURNAL] = [*(ann.get(JOURNAL) or []), entry][-200:]
            main._write_annotations(project_id, ann, server_state=True)
        note = _send(project_id, request, {s.get("condition_id") for s in before})
    if unmeasured:
        note = (f"{len(unmeasured)} kept shape{'s have' if len(unmeasured) != 1 else ' has'} no measured quantity yet (no "
                "confirmed scale on its sheet): the estimate leaves it out until it is measured. Set and confirm the "
                "sheet's scale, or open it on the canvas. " + (note or "")).strip()
    return {"state": "applied", "op": op, "changed": len(before), "undo_id": entry["id"], "rows": view["rows"],
            "totals": view["totals"], **({"measured": sorted(ruled)} if ruled else {}),
            **({"unmeasured": unmeasured} if unmeasured else {}), **({"note": note} if note else {})}


def undo(project_id: str, request, undo_id: str) -> dict:
    """Put the shapes of one run back exactly as they were (once)."""
    import main
    from project_lock import project_write_lock
    _require_editor(request)
    with project_write_lock(project_id):
        with main._ANN_LOCK:
            ann = main._read_annotations(project_id)
            entry = next((e for e in ann.get(JOURNAL) or [] if e.get("id") == undo_id), None)
            if entry is None:
                raise HTTPException(404, "nothing to undo under that id")
            if entry.get("undone"):
                raise HTTPException(409, "already undone")
            shapes = ann.setdefault("shapes", [])
            by_id = {s.get("id"): i for i, s in enumerate(shapes)}
            back = {s["id"] for s in entry["shapes"]}
            for s in entry["shapes"]:
                if s["id"] in by_id:
                    shapes[by_id[s["id"]]] = copy.deepcopy(s)
                else:
                    shapes.append(copy.deepcopy(s))
            ann[TOMBS] = [t for t in ann.get(TOMBS) or [] if t.get("shape_id") not in back]
            entry["undone"] = True
            entry["undone_ts"] = datetime.now(timezone.utc).isoformat()
            from agent_runtime.approvals import KEY as APPROVALS
            for rec in (ann.get(APPROVALS) or {}).values():      # the card that did it reads "Undone" after a reload
                if (rec.get("result") or {}).get("undo_id") == undo_id:
                    rec["result"]["undone"] = True
            main._write_annotations(project_id, ann, server_state=True)
        note = _send(project_id, request, {s.get("condition_id") for s in entry["shapes"]})
    return {"state": "undone", "restored": len(back), **({"note": note} if note else {})}
