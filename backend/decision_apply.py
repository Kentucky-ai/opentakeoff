"""Apply a question's answer to the takeoff and the estimate (UI rewrite 2026-10-30, audit #28).

A question an AI takeoff raised names the shape it is about and, per option, the code the answer books it to
(procedures.engine: relates_to {shapes, option_codes, option_conditions}). When the answer differs from what the canvas
carries, "Apply to estimate" moves the shape to the answered condition (or dismisses a suggestion the answer leaves
out). Before anything changes, the preview shows the shapes that move and, for kept shapes (only kept quantities reach
the estimate), the estimate lines and dollars that change: the current estimate re-priced with the moved quantities,
line by line (estimate_diff's line identity). After applying, the takeoff is re-sent to the estimate the way the
canvas sends it (main._commit_annotations) and the answer reports the bid total before and after.

    GET  /api/projects/{id}/questions/{qid}/apply?choice=B   the preview (writes nothing)
    POST /api/projects/{id}/questions/{qid}/apply {choice}   apply it

Only a person applies an answer (an agent principal is refused, as for answering)."""
from __future__ import annotations

import re

import logging

from fastapi import APIRouter, Depends, HTTPException, Query, Request
from pydantic import BaseModel, Field

import store
from deps import current_user, is_read_only, require_auth

log = logging.getLogger("spline.decisions")
router = APIRouter()

_FIELD = {"SF": "area_sf", "LF": "perimeter_lf"}     # the scope measure a moved quantity lands in


def _question(project_id: str, qid: str):
    from modules.estimator_guide import pipeline
    if not store.is_safe_id(project_id or "") or store.get_project(project_id) is None:
        raise HTTPException(404, "project not found")
    model = pipeline.load_model(project_id)
    q = next((x for x in (model.questions if model else []) if x.id == qid), None)
    if q is None:
        raise HTTPException(404, "question not found")
    return model, q


def _gate(project_id: str, request: Request, write: bool) -> dict:
    from project_access import can_access
    u = current_user(request)
    if not can_access(project_id, u, "edit" if write else "read"):
        raise HTTPException(403, "you don't have access to this project")
    if write and (u.get("role") in ("agent", "service") or is_read_only(u)):
        raise HTTPException(403, "the estimator applies an answer — an agent can raise a question, not apply one")
    return u


def _choice(q, choice: str | None) -> tuple[str, int]:
    key = (choice or q.choice or "").strip().upper()
    keys = [o.key for o in q.options]
    if not key:
        raise HTTPException(409, "Answer the question first.")
    if key not in keys:
        raise HTTPException(400, f"choice must be one of {keys}")
    return key, keys.index(key)


def plan(ann: dict, q, idx: int) -> dict:
    """What applying option `idx` changes on the canvas: {applicable, why, target, moves: [{shape …, from, to}]}."""
    from ai_takeoff_api import _shape_qty
    from project_record.schema import canonical
    rel = q.relates_to or {}
    shapes = [s for s in rel.get("shapes") or [] if s]
    codes, conds = rel.get("option_codes") or [], rel.get("option_conditions") or []
    code = codes[idx] if idx < len(codes) else ""
    cond_id = conds[idx] if idx < len(conds) else ""
    if not shapes and rel.get("rows"):
        return _row_plan(ann, q, idx, rel)
    if not shapes:
        inferred = _contradicted_rows(ann, q, idx)
        if inferred:
            return {"applicable": True, "kind": "rows", "remove": inferred, "moves": [], "inferred": True}
        return {"applicable": False, "why": "This answer doesn't move a shape or leave out a build-up row, so applying changes "
                                           "nothing. If it changes a quantity (a length, a waste %), edit that row by hand."}
    conditions = [c for c in ann.get("conditions") or [] if isinstance(c, dict)]
    by_id = {c.get("id"): c for c in conditions}
    on = {s.get("id"): s for s in ann.get("shapes") or [] if isinstance(s, dict)}
    present = [on[s] for s in shapes if s in on]
    if not present:
        return {"applicable": False, "why": "The shape this question is about is no longer on the canvas."}
    leave_out = code == "-"
    target = None
    if not leave_out:
        target = by_id.get(cond_id) or next((c for c in conditions if code and canonical(c.get("finish_tag") or c.get("tag"))
                                             == canonical(code)), None)
        if target is None:
            return {"applicable": False, "why": (f"There's no {code} condition on the canvas yet. Add it, then apply the answer."
                                                 if code else "This answer doesn't name a condition to move the item to. "
                                                              "Set it on the canvas.")}
    moves = []
    for s in present:
        unit, qty = _shape_qty(s)
        src = by_id.get(s.get("condition_id")) or {}
        moves.append({"shape_id": s["id"], "sheet_id": s.get("sheet_id") or "", "unit": unit, "qty": round(qty, 2),
                      "kept": (s.get("origin") or {}).get("reviewed") is not False,
                      "from": {"condition_id": s.get("condition_id") or "", "tag": src.get("finish_tag") or src.get("tag") or ""},
                      "to": None if leave_out else {"condition_id": target["id"],
                                                    "tag": target.get("finish_tag") or target.get("tag") or ""}})
    if leave_out and any(m["kept"] for m in moves):
        return {"applicable": False, "why": "The answer leaves this item out, but it is already kept. Delete it on the canvas "
                                           "if it should not be in the takeoff.", "moves": moves}
    pending = [m for m in moves if leave_out or m["from"]["condition_id"] != m["to"]["condition_id"]]
    if not pending:
        return {"applicable": False, "already": True, "why": "The canvas already carries this answer.", "moves": moves}
    if not leave_out:
        # a takeoff moves only to a condition that measures it (W2): an outline never lands in an LF-only base
        from shape_measure import refuse_move
        why = refuse_move([s for s in present if s.get("id") in {m["shape_id"] for m in pending}], target)
        if why:
            return {"applicable": False, "why": why, "moves": moves}
    return {"applicable": True, "leave_out": leave_out, "target": None if leave_out else moves[0]["to"], "moves": pending}


_REMOVES = ("remove the placeholder", "remove the row", "not needed", "by others")

_LEAVE_OUT = ("leave out", "leave off", "omit", "exclude", "don't count", "do not count", "don't carry", "do not carry",
              "delete", "remove", "drop", "not needed", "by others", "no ")
_STOP = re.compile(r"[.;]| carry | keep | add | include ")


def _row_phrase(item: str) -> str:
    """'Starter strip' -> 'starter'; 'Roof covering (squares, waste included)' -> 'roof covering'; 'Drip edge' -> 'drip edge'."""
    words = re.sub(r"\(.*?\)", " ", item or "").lower().replace("/", " ").split()
    words = [w for w in words if w.isalpha()]
    if not words:
        return ""
    return words[0] if len(words) == 1 or (len(words[0]) >= 6 and words[1] in ("strip", "roll", "rolls", "sheet")) else " ".join(words[:2])


def _contradicted_rows(ann: dict, q, idx: int) -> list[dict]:
    """Trade round 2026-11-21: the agent raised "A: leave out the underlayment and the starter" while its own suite rows
    for underlayment and starter sat on RF-FIELD. An answer that leaves an item out withdraws the build-up rows it names,
    even when the agent didn't link them to the question. Only the words after a leave-out verb count."""
    opts = getattr(q, "options", None) or []
    if idx >= len(opts):
        return []
    opt = opts[idx]
    text = f" {opt.label} {getattr(opt, 'detail', '') or ''} ".lower().replace("\u2019", "'")
    spans = []
    for verb in _LEAVE_OUT:
        start = 0
        while (i := text.find(verb, start)) >= 0:
            rest = text[i + len(verb):]
            m = _STOP.search(rest)
            spans.append(rest[: m.start()] if m else rest)
            start = i + len(verb)
    if not spans:
        return []
    found = []
    for c in ann.get("conditions") or []:
        if not isinstance(c, dict):
            continue
        for r in c.get("buildup") or []:
            if not isinstance(r, dict):
                continue
            ph = _row_phrase(r.get("item") or "")
            if ph and any(re.search(rf"\b{re.escape(ph)}", sp) for sp in spans):
                found.append({"condition_id": c["id"], "tag": c.get("finish_tag") or c.get("tag") or "", "row_key": r.get("key"),
                              "item": r.get("item") or r.get("role") or "row"})
    return found


def _row_plan(ann: dict, q, idx: int, rel: dict) -> dict:
    """A question about a condition's build-up row (a placeholder the documents left open: the adhesive for a carpet,
    say). The answer that removes it takes the row off the condition; an answer that carries it changes nothing
    (retest 2026-11-21: "Not needed on this job / by others — remove the placeholder" told the estimator to do it by hand)."""
    opt = q.options[idx]
    words = f"{opt.label} {getattr(opt, 'detail', '') or ''}".lower()
    rows, cond_ids = set(rel.get("rows") or []), set(rel.get("conditions") or [])
    found = []
    for c in ann.get("conditions") or []:
        if not isinstance(c, dict) or (cond_ids and c.get("id") not in cond_ids):
            continue
        for r in c.get("buildup") or []:
            if isinstance(r, dict) and r.get("key") in rows:
                found.append({"condition_id": c["id"], "tag": c.get("finish_tag") or c.get("tag") or "", "row_key": r["key"],
                              "item": r.get("item") or r.get("role") or "row"})
    if not any(w in words for w in _REMOVES):
        return {"applicable": False, "already": True, "kind": "rows",
                "why": "This answer keeps the row on the condition, so the estimate already carries it."}
    if not found:
        return {"applicable": False, "already": True, "kind": "rows", "why": "That row is no longer on the condition."}
    return {"applicable": True, "kind": "rows", "remove": found, "moves": []}


def _norm(tag) -> str:
    from modules.estimator_guide.extract_merge import norm_tag
    return norm_tag(tag or "")


def estimate_effect(project_id: str, model, moves: list[dict]) -> dict:
    """The estimate lines and dollars the kept moves change: the current estimate, and the same estimate re-priced with
    each kept quantity moved from its condition's scope to the answer's. Suggestions change nothing until kept."""
    kept = [m for m in moves if m["kept"] and m.get("to")]
    if not kept:
        return {"changes": False, "note": "These are still suggestions: the estimate changes when you keep them.", "lines": []}
    if model is None or not model.scope_items:
        return {"changes": False, "note": "There is no estimate yet to change.", "lines": []}
    import estimate_diff
    import pricing as pricing_mod
    from modules.estimator_guide.engines import takeoff as takeoff_engine
    sim = model.model_copy(deep=True)
    scopes = {_norm(s.finish_tag): s for s in sim.scope_items if s.finish_tag}
    notes = []
    for m in kept:
        field = _FIELD.get(m["unit"])
        src, dst = scopes.get(_norm(m["from"]["tag"])), scopes.get(_norm(m["to"]["tag"]))
        if not field:
            notes.append(f"{m['unit']} counts are re-totalled when the takeoff is sent to the estimate")
            continue
        if src is not None:
            setattr(src.measure, field, max(0.0, float(getattr(src.measure, field) or 0) - m["qty"]))
        if dst is not None:
            setattr(dst.measure, field, float(getattr(dst.measure, field) or 0) + m["qty"])
        else:
            notes.append(f"{m['to']['tag']} has no estimate line yet; it gets one when the takeoff is sent")
    base = model.model_copy(deep=True)
    try:
        # both sides through the same takeoff and pricing, so the difference is the move and nothing else
        takeoff_engine.run_takeoff(base)
        before = pricing_mod.price_model(base)
        takeoff_engine.run_takeoff(sim)
        after = pricing_mod.price_model(sim)
    except Exception:   # noqa: BLE001 - the preview says it could not price, never a wrong number
        log.warning("decision apply: pricing preview failed for %s", project_id, exc_info=True)
        return {"changes": True, "priced": False, "note": "The estimate could not be priced for a preview.", "lines": []}
    a, b = estimate_diff._group(before, base), estimate_diff._group(after, sim)
    lines = []
    for key in list(dict.fromkeys([*a, *b])):
        x, y = a.get(key) or {}, b.get(key) or {}
        dq = (y.get("qty") or 0) - (x.get("qty") or 0)
        dx = (y.get("extended") or 0) - (x.get("extended") or 0)
        if abs(dq) < 1e-6 and abs(dx) < 0.005:
            continue
        ref = y or x
        lines.append({"item": ref.get("item") or ref.get("label") or "", "role": ref.get("role") or "",
                      "unit": ref.get("unit") or "", "qty_before": x.get("qty"), "qty_after": y.get("qty"),
                      "extended_before": x.get("extended"), "extended_after": y.get("extended"),
                      "delta": round(dx, 2)})
    tb, ta = before["totals"].get("bid_total"), after["totals"].get("bid_total")
    return {"changes": True, "priced": True, "currency": before.get("currency") or "USD", "lines": lines[:30],
            "bid_total_before": tb, "bid_total_after": ta,
            "delta": round((ta or 0) - (tb or 0), 2) if tb is not None and ta is not None else None,
            "note": "; ".join(dict.fromkeys(notes))}


def _read_ann(project_id: str) -> dict:
    import main
    with main.project_write_lock(project_id), main._ANN_LOCK:
        return main._read_annotations(project_id)


@router.get("/api/projects/{project_id}/questions/{qid}/apply")
def preview(project_id: str, qid: str, request: Request, choice: str | None = Query(None, max_length=4),
            _: None = Depends(require_auth)) -> dict:
    model, q = _question(project_id, qid)
    _gate(project_id, request, write=False)
    key, idx = _choice(q, choice)
    out = plan(_read_ann(project_id), q, idx)
    out.update(choice=key, option=q.options[idx].label, carried=q.carried)
    if out.get("applicable") and out.get("kind") == "rows":
        out["estimate"] = {"changes": True, "priced": False, "lines": [],
                           "note": "The estimate re-prices without " + ", ".join(sorted({r["item"] for r in out["remove"]})) + " when you apply."}
    elif out.get("applicable"):
        out["estimate"] = estimate_effect(project_id, model, out["moves"])
    return out


class ApplyBody(BaseModel):
    choice: str | None = Field(default=None, max_length=4)


@router.post("/api/projects/{project_id}/questions/{qid}/apply")
def apply(project_id: str, qid: str, body: ApplyBody, request: Request, _: None = Depends(require_auth)) -> dict:
    import main
    from modules.estimator_guide import pipeline
    _gate(project_id, request, write=True)
    model, q = _question(project_id, qid)
    key, idx = _choice(q, body.choice)
    with main.project_write_lock(project_id):
        with main._ANN_LOCK:
            ann = main._read_annotations(project_id)
            p = plan(ann, q, idx)
            if not p.get("applicable"):
                raise HTTPException(409, p.get("why") or "Nothing to apply.")
            ids = {m["shape_id"] for m in p["moves"]}
            if p.get("kind") == "rows":
                gone = {(r["condition_id"], r["row_key"]) for r in p["remove"]}
                for c in ann.get("conditions") or []:
                    if isinstance(c, dict) and c.get("buildup"):
                        # remember suite rows the answer left out, so a rerun of that suite doesn't put them back
                        for r in c["buildup"]:
                            src = (r.get("source") or {}) if isinstance(r, dict) else {}
                            if (c.get("id"), r.get("key") if isinstance(r, dict) else None) in gone and src.get("row"):
                                c.setdefault("declined_rows", []).append({"suite": src.get("suite"), "tool": src.get("tool"),
                                                                          "row": src["row"], "item": r.get("item"), "by": qid})
                        c["buildup"] = [r for r in c["buildup"] if not (isinstance(r, dict) and (c.get("id"), r.get("key")) in gone)]
            elif p.get("leave_out"):
                ann["shapes"] = [s for s in ann.get("shapes") or [] if not (isinstance(s, dict) and s.get("id") in ids)]
            else:
                for s in ann.get("shapes") or []:
                    if isinstance(s, dict) and s.get("id") in ids:
                        s["condition_id"] = p["target"]["condition_id"]
            main._write_annotations(project_id, ann, server_state=True)
        before = after = None
        pending_note = ""
        if p.get("kind") == "rows" or (any(m["kept"] for m in p["moves"]) and not p.get("leave_out")):
            # kept quantities changed: send the takeoff to the estimate the way the canvas does, then price it
            try:
                before = main_price(project_id, model)
                main._commit_annotations(project_id, request, {}, {})
                after = main_price(project_id, pipeline.load_model(project_id))
            except HTTPException as exc:
                if p.get("kind") != "rows":
                    raise
                # the rows are already off the condition; the estimate catches up on the next send (e.g. once the scale
                # is confirmed). Trade round 2026-11-21: answering returned an error after the rows were removed.
                pending_note = f"Rows removed. The estimate updates on the next send: {exc.detail}"
            except Exception:   # noqa: BLE001 - the move stands; the estimate tab says to re-send
                log.warning("decision apply: commit after the move failed for %s", project_id, exc_info=True)
    moved = len(p["moves"])
    if p.get("kind") == "rows":
        return {"applied": True, "choice": key, "removed": [r["item"] for r in p["remove"]], "moved": 0, "dismissed": 0,
                "target": None, "bid_total_before": before, "bid_total_after": after, **({"note": pending_note} if pending_note else {})}
    return {"applied": True, "choice": key, "moved": 0 if p.get("leave_out") else moved,
            "dismissed": moved if p.get("leave_out") else 0, "target": p.get("target"),
            "bid_total_before": before, "bid_total_after": after}


def main_price(project_id: str, model):
    import pricing as pricing_mod
    if model is None:
        return None
    return pricing_mod.price_model(model)["totals"].get("bid_total")
