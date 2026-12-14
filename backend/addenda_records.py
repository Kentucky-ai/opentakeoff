"""Addendum records that match real addenda, and the intake around them (revisions plan 0.9, 1.1, 1.2, 1.6).

* Items: what the addendum says, item by item (``addendum_items``: drawing / spec_section / bid_form / qa / date_change /
  general, with sheets and six-digit spec sections). A record may have NO file (two of four public addenda read for the
  research had no drawings): "Addendum 3 — bid date moved to 12/18" is a record. Items are suggested FREE from the
  addendum's own page text (or the text typed into the record) by the regex extractor; the paid reader (``read-items``)
  returns items the person saves here.
* Progress: received → read → priced → subs notified → acknowledged. Received is the record itself; read and subs
  notified are the estimator's ticks; priced is the money view's "Mark priced" (or "no cost impact"); acknowledged is
  the proposal's acknowledgement (addenda_ack: never automatic).
* A sketch (SK-1) attaches to a sheet without superseding it.
* Intake: does an upload re-issue sheet numbers the project has (``sheet_identity.revision_check``), and the staged
  state that keeps an addendum's file out of the plan set until it is recorded or added as new sheets.

Everything here is free. Sheet numbers come from the open-source reader (sheet_identity), never the Plan Indexer.
"""
from __future__ import annotations

import logging
from pathlib import Path

from fastapi import APIRouter, Depends, HTTPException, Query, Request
from pydantic import BaseModel, Field

import addendum_items
from deps import current_user, require_auth

log = logging.getLogger("spline.addenda_records")
router = APIRouter(dependencies=[Depends(require_auth)])

STEPS = ("received", "read", "priced", "subs_notified", "acknowledged")
MARKS = ("read", "subs_notified")     # the ticks a person sets; the rest follow from the record


def clean_items(rows) -> list[dict]:
    import addenda
    try:
        return addendum_items.clean_items(rows or [])
    except addendum_items.ItemError as e:
        raise addenda.AddendumError(str(e), 422) from None


def progress(project: dict, rec: dict) -> list[dict]:
    import addenda_ack
    marks = rec.get("marks") if isinstance(rec.get("marks"), dict) else {}
    priced = rec.get("priced") if isinstance(rec.get("priced"), dict) else {}
    ack = addenda_ack.state(project, rec)
    out = []
    for step in STEPS:
        m = marks.get(step) if isinstance(marks.get(step), dict) else {}
        if step == "received":
            done, at, by = True, m.get("at") or rec.get("created_at"), m.get("by") or rec.get("created_by")
        elif step == "priced":
            done = bool(priced.get("snapshot_id")) or rec.get("money_state") == "no_cost_impact"
            at, by = priced.get("at"), priced.get("by")
        elif step == "acknowledged":
            done, at, by = ack["ack"] in ("acknowledged", "not_required"), ack.get("at"), ack.get("by")
        else:
            done, at, by = bool(m), m.get("at"), m.get("by")
        out.append({"step": step, "done": done, **({"at": at} if at else {}), **({"by": by} if by else {}),
                    **({"not_required": True} if step == "acknowledged" and ack["ack"] == "not_required" else {})})
    return out


def annotate(project: dict, rec: dict) -> dict:
    """The fields GET /addenda adds to each record: its items and where it stands."""
    steps = progress(project, rec)
    nxt = next((s["step"] for s in steps if not s["done"]), None)
    return {"items": rec.get("items") or [], "progress": steps, "next_step": nxt}


def sketch_rows(kind: str, rows: list[dict]) -> list[dict]:
    """A sketch attaches to the sheet it clarifies; it never supersedes it (that sheet keeps counting)."""
    if kind != "sketch":
        return rows
    out = []
    for r in rows:
        cand = (r.get("candidates") or [{}])[0] if r.get("status") in ("linked", "suggested", "ambiguous") else {}
        if r.get("status") in ("linked", "suggested", "ambiguous"):
            r = {**r, "status": "attached", "revises": None, "match": None, "attaches_to": cand.get("sheet_id"),
                 "reason": f"a sketch: attached to {cand.get('sheet_no') or cand.get('sheet_id')}, it replaces nothing"}
        out.append(r)
    return out


def free_numbers(project_id: str, record: dict) -> dict[str, str]:
    """Without the Plan Indexer: {sheet key: number} the free reader has read (never reads here; the record read them)."""
    import sheet_identity
    if not sheet_identity.free_path():
        return {}
    try:
        return sheet_identity.numbers(project_id, record, read=False)
    except Exception:   # noqa: BLE001 - labels only
        log.debug("free numbers unavailable for %s", project_id, exc_info=True)
        return {}


def fill_numbers(rows: list[dict], nos: dict[str, str]) -> None:
    """Name each row the free reader read and nothing else named (B02: "A2.1 · addendum_02 p.2", not "— · …")."""
    if not nos:
        return
    for r in rows:
        if isinstance(r, dict) and not r.get("sheet_no") and nos.get(r.get("sheet_id")):
            r["sheet_no"] = nos[r["sheet_id"]]
            r.setdefault("read_by", "open_source_reader")


# ── routes ─────────────────────────────────────────────────────────────────────────────────────────────────────────

def _project(project_id: str) -> dict:
    import store
    if not store.is_safe_id(project_id):
        raise HTTPException(404, "not found")
    rec = store.get_project(project_id)
    if rec is None:
        raise HTTPException(404, "project not found")
    return rec


def _actor(request: Request) -> tuple[str, bool]:
    u = current_user(request)
    is_agent = u.get("role") == "agent"
    return ("agent:mcp" if is_agent else (u.get("name") or u.get("role") or "")), is_agent


@router.get("/api/projects/{project_id}/revision-check")
def revision_check(project_id: str, request: Request, files: list[str] = Query(default=[])) -> dict:
    """FREE: for each named upload, the sheet numbers its pages print and the live sheets that already carry them.
    ``looks_like_revision`` → the app asks "Record as an addendum, or add as new sheets?" (plan 1.2)."""
    current_user(request)
    _project(project_id)
    import sheet_identity
    return sheet_identity.revision_check(project_id, files)


class StagingBody(BaseModel):
    files: list[str] = Field(default_factory=list, max_length=200)
    staged: bool = True
    choice: str = Field(default="", max_length=20)    # "sheets": the person chose "Add as new sheets"


@router.post("/api/projects/{project_id}/documents/staging")
def staging(project_id: str, body: StagingBody, request: Request) -> dict:
    """Hold uploaded files out of the plan set until they are recorded as an addendum (staged), or let them join it
    ("Add as new sheets"). A file a record owns is never staged."""
    actor, _ = _actor(request)
    _project(project_id)
    import sheet_identity
    import store
    if body.choice not in ("", "sheets", "addendum"):
        raise HTTPException(422, "choice is sheets or addendum")
    done: dict = {}
    in_use: set = set()
    if body.staged:
        import main
        ann = main._read_annotations(project_id)
        in_use = {str(x.get("sheet_id") or "").split("#", 1)[0] for k in ("shapes", "markups")
                  for x in ann.get(k) or [] if isinstance(x, dict) and x.get("sheet_id")}

    def write(cur: dict) -> None:
        if body.staged:
            done["files"] = sheet_identity.stage(cur, body.files, actor=actor, in_use=in_use)
        else:
            done["files"] = sheet_identity.unstage(cur, body.files, choice=body.choice, actor=actor)

    import main
    with main.project_write_lock(project_id):
        cur = store.mutate_project(project_id, write)
    staged = [e["name"] for e in cur.get("source_files") or [] if isinstance(e, dict) and e.get("staged")]
    out = {"project_id": project_id, "changed": done.get("files") or [], "staged": staged}
    if body.staged:      # a base file, or one holding takeoffs or markups, stays in the plan set
        out["refused"] = sorted({Path(str(n)).name for n in body.files} - set(out["changed"]) - set(staged))
    return out


class RecordPatch(BaseModel):
    items: list[dict] | None = Field(default=None, max_length=addendum_items.MAX_ITEMS)
    marks: dict[str, bool] | None = None          # {"read": true, "subs_notified": false}
    description: str | None = Field(default=None, max_length=2000)
    date: str | None = Field(default=None, max_length=10)
    received: str | None = Field(default=None, max_length=10)


@router.patch("/api/projects/{project_id}/addenda/{addendum_id}")
def update_record(project_id: str, addendum_id: str, body: RecordPatch, request: Request) -> dict:
    """Save what the addendum says (items), tick read / subs notified, or correct its dates or description. Moves no
    quantity and never acknowledges it."""
    import addenda
    import store
    actor, is_agent = _actor(request)
    _project(project_id)
    if body.marks and is_agent:
        raise HTTPException(403, "ticking an addendum read or the subs notified is the estimator's call")
    for k in (body.marks or {}):
        if k not in MARKS:
            raise HTTPException(422, f"marks are {', '.join(MARKS)}")
    try:
        items = clean_items(body.items) if body.items is not None else None
    except addenda.AddendumError as e:
        raise HTTPException(e.status, str(e)) from None

    def write(cur: dict) -> None:
        rec = next((a for a in addenda.records(cur) if a.get("id") == addendum_id), None)
        if rec is None:
            raise addenda.AddendumError("addendum not found", 404)
        if items is not None:
            rec["items"] = items
        for k, on in (body.marks or {}).items():
            m = rec.setdefault("marks", {})
            if on:
                m[k] = {"at": addenda.now(), "by": actor}
            else:
                m.pop(k, None)
        if body.description is not None:
            rec["description"] = body.description.strip()
        for k in ("date", "received"):
            v = getattr(body, k)
            if v is not None:
                rec[k] = v.strip()[:10]

    import main
    try:
        with main.project_write_lock(project_id):
            cur = store.mutate_project(project_id, write)
    except addenda.AddendumError as e:
        raise HTTPException(e.status, str(e)) from None
    return main._addenda_payload(project_id, cur)


class SuggestBody(BaseModel):
    text: str = Field(default="", max_length=60000)


@router.post("/api/projects/{project_id}/addenda/suggest-items")
def suggest_items(project_id: str, body: SuggestBody, request: Request) -> dict:
    """FREE: the sheet numbers and spec sections a text names (a record typed in with no file, or pasted from the
    addendum's email), cut into suggested items. A regex: suggestions a person ticks, never facts."""
    current_user(request)
    project = _project(project_id)
    known = sorted(set(free_numbers(project_id, project).values()))
    got = addendum_items.suggest(body.text, known)
    return {"source": "regex", **got, "items": addendum_items.split_items(body.text, known)}
