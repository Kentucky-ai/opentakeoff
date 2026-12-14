"""Estimate pencil for the local (files-mode) app: an agent's estimate write waits for a person's Keep or Dismiss.

With collaboration storage the Assistant's and the MCP server's estimate writes are held as pencil proposals
(collab/team/proposals.py) and applied only when a person keeps them. The desktop app runs on files, where there was no such
store: an agent's add-on, scope measure, markup or alternate was applied the moment it arrived (found by hand, sweep 09:
an agent scope-measure of 99 SF changed the estimate with no review). This module is the files counterpart, at the route
level: `main._local_pencil` hands it an agent's request to an estimate-writing route, it saves the request in the
project's folder (estimate_proposals.json) and answers `proposal_saved` as the collaboration store does, and the same
GET / review routes (collab/team/proposals_api.py) list and decide them. Keeping a proposal replays the stored request as the
person who kept it, so the write goes through every check the route has and is theirs in the log; dismissing drops it.

Price edits, typed quantities and the batch of prices/packs/waste keep their own approval card (agent_runtime.
protected_actions) and are not held here. Notes, suggestions, RFIs and walkthroughs are not the estimate.
"""
from __future__ import annotations
import durable

import json
import os
import re
import tempfile
import threading
import uuid
from datetime import datetime, timezone

from fastapi import HTTPException

import store

FILE = "estimate_proposals.json"
_LOCK = threading.RLock()

# estimate-writing routes an agent reaches that have no approval card of their own (scope/merge and templates do)
ROUTES = ("scope-measure", "container-rounding", "estimating-rules", "attic-stock", "alternates")
ROUTE_PREFIXES = ("apply-template/",)
EDIT_NOT_ESTIMATE = {"notes", "suggestions", "rfi", "walkthrough"}
EDIT_APPROVAL_CARD = {"finish_price", "labor_override", "installed_price"}     # agent_runtime.protected_actions
_PATH = re.compile(r"^/api/projects/([^/]+)/(.+?)/?$")


def _file(pid):
    return store.PROJECTS_DIR / pid / FILE


def _load(pid) -> list[dict]:
    try:
        rows = json.loads(_file(pid).read_text())
        return rows if isinstance(rows, list) else []
    except (OSError, ValueError):
        return []


def _save(pid, rows) -> None:
    folder = store.PROJECTS_DIR / pid
    fd, name = tempfile.mkstemp(dir=folder, suffix=".tmp")
    with os.fdopen(fd, "w") as out:
        json.dump(rows, out)
    durable.replace(name, _file(pid))


def route_of(path: str):
    """(project id, route) when `path` is an estimate-writing route, else None."""
    match = _PATH.match(path)
    if not match or not store.is_safe_id(match.group(1)):
        return None
    route = match.group(2)
    if route == "edit" or route in ROUTES or any(route.startswith(p) for p in ROUTE_PREFIXES):
        return match.group(1), route
    return None


def held(route: str, body) -> bool:
    """Is this agent request held for a person? (Not a note, and not a price edit with its own approval card.)"""
    if route != "edit":
        return True
    target = str((body or {}).get("target") or "")
    return bool(target) and target not in EDIT_NOT_ESTIMATE and target not in EDIT_APPROVAL_CARD


# ── what the card shows ─────────────────────────────────────────────────────────────────────────────────────────────
def _flat(fields: dict) -> dict:
    out = {}
    for key, value in (fields or {}).items():
        if isinstance(value, dict) and value and all(not isinstance(v, (dict, list)) for v in value.values()):
            out.update({f"{key}.{k}": v for k, v in value.items()})
        else:
            out[key] = value
    return out


def _get(data, path):
    for key in str(path).split("."):
        if isinstance(data, dict):
            data = data.get(key)
        else:
            return None
    return data


def _command(route: str, body: dict, model: dict):
    """(kind, entity id, flat fields, the values they replace, summary) for one held request."""
    model = model or {}
    if route == "scope-measure":
        sid = str(body.get("scope_item_id") or "")
        item = next((s for s in model.get("scope_items") or [] if s.get("id") == sid), {})
        fields = {f"measure.{k}": body[k] for k in ("area_sf", "perimeter_lf", "wall_sf", "count") if body.get(k) is not None}
        what = ", ".join(f"{k.split('.')[-1].replace('_', ' ')} {v:g}" for k, v in fields.items())
        return "scope_item", sid, fields, {k: _get(item, k) for k in fields}, \
            f"Set {item.get('finish_tag') or 'a scope'}: {what or 'its measure'}"
    if route == "edit":
        target, did, fields = str(body.get("target") or ""), str(body.get("id") or ""), _flat(body.get("fields") or {})
        current = {}
        addon = next((a for a in model.get("addons") or [] if a.get("id") == did), {}) if target.startswith("addon") else {}
        item = next((s for s in model.get("scope_items") or [] if s.get("id") == did), {}) if target == "scope_item" else {}
        source = addon or item or model
        current = {k: _get(source, k) for k in fields}
        if target == "addon_add":
            qty, cost = fields.get("qty"), fields.get("unit_cost")
            summary = f"Add line “{fields.get('name') or 'new line'}”" + (f": {qty:g} × ${cost:,.2f}" if isinstance(qty, (int, float)) and isinstance(cost, (int, float)) else "")
        elif target == "addon_update":
            summary = f"Change line “{addon.get('name') or did}”"
        elif target == "addon_delete":
            summary = f"Remove line “{addon.get('name') or did}”"
            fields, current = {"removed": True}, {"removed": False}
        else:
            summary = target.replace("_", " ").capitalize() + (": " + ", ".join(f"{k.split('.')[-1].replace('_', ' ')} {v}" for k, v in list(fields.items())[:4]) if fields else "")
        return target, did, fields, current, summary
    if route.startswith("apply-template/"):
        return "template", route.split("/", 1)[1], {}, {}, "Apply the estimate template"
    fields = _flat(body if isinstance(body, dict) else {})
    fields.pop("base_rev", None)
    return route.replace("/", "_"), "", fields, {k: _get(model, k) for k in fields}, route.replace("-", " ").replace("/", " ").capitalize()


def _model(pid):
    from modules.estimator_guide import pipeline
    model = pipeline.load_model(pid)
    return model.model_dump(mode="json", by_alias=True) if model else None


def propose(pid: str, user: dict, route: str, query: str, body: dict, request_headers: dict | None = None) -> dict | None:
    """Save the agent's request as a pending proposal; the JSON the agent gets back. None = not held (a pass-through)."""
    if not held(route, body) or (body or {}).get("locked_ok"):
        return None                         # not held, or a lock override: the route's own guard answers (an agent never gets one)
    if store.get_project(pid) is None:
        raise HTTPException(404, "project not found")
    import main
    main._guard_locked(pid, False)          # a sent bid's estimate stays as sent: refused now, not at Keep
    if route == "edit":                     # a malformed terms edit is refused now, not saved to change nothing at Keep
        problem = main._bid_terms_problem(str((body or {}).get("target") or ""), (body or {}).get("fields") or {})
        if problem:
            raise HTTPException(422, problem)
    model = _model(pid)
    kind, did, fields, before, summary = _command(route, body, model)
    replay = {k: v for k, v in (body or {}).items() if k != "base_rev"}
    group = (request_headers or {}).get("x-otp-agent-group") or ""
    with _LOCK:
        rows = _load(pid)
        count = sum(1 for r in rows if r.get("status") == "pending")
        if count >= 500:
            raise HTTPException(429, detail={"error": "too_many_proposals", "message": "Review the pending estimate changes before the agent adds more."})
        row = {"id": uuid.uuid4().hex, "group_id": group or _group_for(rows, user),
               "status": "pending", "by": user.get("name", "assistant"), "on_behalf_of": user.get("on_behalf_of", ""),
               "created_at": datetime.now(timezone.utc).isoformat(timespec="seconds"),
               "command": {"kind": kind, "id": did, "op": "update", "fields": fields}, "before_data": before,
               "summary": summary, "request": {"route": route, "query": query, "body": replay}}
        rows.append(row)
        reviewed = [r for r in rows if r.get("status") != "pending"]
        if len(reviewed) > 100:                              # the log of decided ones stays short; pending ones always stay
            drop = {id(r) for r in reviewed[:-100]}
            rows = [r for r in rows if id(r) not in drop]
        _save(pid, rows)
    pending = [r["id"] for r in rows if r["status"] == "pending"]
    out = dict(model or {"project_id": pid})
    return {**out, "proposal_saved": True, "pending_proposals": [row["id"]], "pending_count": len(pending)}


def _group_for(rows, user):
    """One agent turn = the pending proposals the same agent made within the last minute, unless the caller names a group."""
    now = datetime.now(timezone.utc)
    last = next((r for r in reversed(rows) if r.get("status") == "pending"), None)
    if last and last.get("by") == user.get("name") and last.get("on_behalf_of", "") == user.get("on_behalf_of", "") \
            and (now - datetime.fromisoformat(last["created_at"])).total_seconds() < 60:
        return last["group_id"]
    return uuid.uuid4().hex


def _nest(flat: dict) -> dict:
    """{"measure.area_sf": 10} -> {"measure": {"area_sf": 10}}: the shape the card reads a value in (lib/estimateChanges.js)."""
    out: dict = {}
    for path, value in (flat or {}).items():
        node = out
        *head, last = str(path).split(".")
        for key in head:
            node = node.setdefault(key, {})
        node[last] = value
    return out


def _decorate(row, seq):
    return {"id": row["id"], "group_id": row["group_id"], "status": row["status"], "by": row["by"], "on_behalf_of": row.get("on_behalf_of", ""),
            "command": row["command"], "before_data": _nest(row["before_data"]), "base_seq": 0, "seq": seq, "summary": row["summary"], "href": None,
            "created_at": row["created_at"]}


def listing(pid: str, user: dict, can_review: bool, offset: int, limit, entity_kind, entity_id) -> dict:
    with _LOCK:
        rows = [r for r in _load(pid) if r.get("status") == "pending"]
    if entity_kind:
        rows = [r for r in rows if r["command"]["kind"] == entity_kind]
    if entity_id:
        rows = [r for r in rows if r["command"]["id"] == entity_id]
    page_limit = limit if limit is not None else (5 if user.get("role") in ("agent", "service", "system") else None)
    total = len(rows)
    page = rows[offset:offset + page_limit] if page_limit else rows[offset:]
    end = offset + len(page)
    return {"proposals": [_decorate(r, offset + i + 1) for i, r in enumerate(page)], "seq": len(_load(pid)), "can_review": can_review,
            "total": total, "offset": offset, "limit": page_limit, "has_more": end < total, "next_offset": end if end < total else None}


def review(pid: str, request, accept: bool, proposal_ids: list[str], partial: bool) -> dict:
    """Keep (replay each request as the reviewer) or dismiss the turn the first id belongs to; every id must be of it."""
    with _LOCK:
        rows = _load(pid)
        by_id = {r["id"]: r for r in rows}
        first = by_id.get(proposal_ids[0])
        if not first:
            raise HTTPException(404, "estimate proposal not found")
        if first["status"] != "pending":
            raise HTTPException(409, {"error": "proposal_reviewed", "message": "This proposal was already reviewed."})
        turn = [r for r in rows if r["status"] == "pending" and r["group_id"] == first["group_id"]]
        ids = set(proposal_ids)
        if partial:
            if not ids <= {r["id"] for r in turn}:
                raise HTTPException(409, {"error": "proposal_changed", "message": "These suggestions were already reviewed or replaced. Review the updated turn."})
            turn = [r for r in turn if r["id"] in ids]
        elif ids != {r["id"] for r in turn}:
            raise HTTPException(409, {"error": "proposal_changed", "message": "The agent added suggestions after you opened this turn. Review the updated turn."})
    done = []
    if accept:
        model = _model(pid)
        for row in turn:                                   # nothing applies if a value moved since the agent looked
            kind, did, fields, before, _ = row["command"]["kind"], row["command"]["id"], row["command"]["fields"], row["before_data"], None
            now = _command(row["request"]["route"], row["request"]["body"], model)[3]
            if any(before.get(k) is not None and now.get(k) != before.get(k) for k in before):
                raise HTTPException(409, {"error": "proposal_conflict", "message": "Accepted values changed after the proposal. Ask the agent to update it."})
        for row in turn:
            _replay(pid, request, row)
            done.append(row["id"])
            _mark(pid, [row["id"]], "accepted", request)
    else:
        done = [r["id"] for r in turn]
        _mark(pid, done, "rejected", request)
    return {"seq": len(_load(pid)), "ops": [], "group_id": first["group_id"], "reviewed": done}


def _mark(pid, ids, status, request):
    from deps import current_user
    with _LOCK:
        rows = _load(pid)
        for row in rows:
            if row["id"] in ids:
                row.update(status=status, reviewed_by=current_user(request).get("name", ""),
                           reviewed_at=datetime.now(timezone.utc).isoformat(timespec="seconds"))
        _save(pid, rows)


def _replay(pid, request, row):
    """The stored request, made again as the person who kept it (their cookie, every check the route has)."""
    from starlette.testclient import TestClient
    import main
    headers = {k: v for k, v in request.headers.items() if k.lower() in ("cookie", "authorization", "x-otp-session-id")}
    client = TestClient(main.app, base_url="http://127.0.0.1")      # no lifespan: the app is already running
    url = f"/api/projects/{pid}/{row['request']['route']}" + (f"?{row['request']['query']}" if row["request"].get("query") else "")
    response = client.post(url, json=row["request"]["body"], headers=headers)
    if response.status_code >= 400:
        try:
            detail = response.json().get("detail")
        except ValueError:
            detail = response.text[:200]
        message = detail.get("message") if isinstance(detail, dict) else detail
        raise HTTPException(409, {"error": "proposal_failed", "message": f"That change could not be kept: {message or response.status_code}"})
