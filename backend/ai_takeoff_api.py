"""The AI takeoff launcher (UI rewrite 2026-10-30, audit #19 / #20 / #21): a trade's takeoff run from a button on the
canvas, with its scope chosen and shown before it starts, instead of a chat message whose sheets were guessed.

It runs the same server procedure the assistant's run_takeoff tool runs (procedures.engine: sheets, scale, scope,
measure, assign, quantities, reconcile, suggestions), with the person's own hands: a turn token for them limited to the
sheets they chose (floor_auto.Loopback), so every write keeps its auth, sheet scope and suggestion contract. No model is
called, so no AI key is needed for it.

    GET  /api/projects/{id}/ai-takeoff/scope                 trades this plan set supports, each with its sheets
    GET  /api/projects/{id}/ai-takeoff/preview?trade&sheets  what a run would cover: codes in scope, scale per sheet
    POST /api/projects/{id}/ai-takeoff                       {trade, sheets}: start; the run's sheets are exactly these
    GET  /api/projects/{id}/ai-takeoff/runs                  this project's recent runs, newest first
    GET  /api/projects/{id}/ai-takeoff/runs/{run_id}         progress (plain stages, per sheet) and the result card
    POST /api/projects/{id}/ai-takeoff/runs/{run_id}/stop    ends the run between its steps
    GET  /api/projects/{id}/ai-takeoff/tally?sheets          kept vs suggested per condition on those sheets, live

A run is a small JSON file in the workspace (ai_takeoff/<project>/<run>.json) so its card survives a reload; a run that
was still going when the server restarted reads as interrupted, never as finished."""
from __future__ import annotations
import durable

import json
import logging
import re
import secrets
import threading
import time
from pathlib import Path

from fastapi import APIRouter, Depends, HTTPException, Query, Request
from pydantic import BaseModel, Field

import config
import store
from deps import current_user, is_read_only, require_auth

log = logging.getLogger("spline.ai_takeoff")
router = APIRouter()

MAX_SHEETS = 12          # procedures.engine.MAX_SHEETS: one run's sheets
KEEP_RUNS = 20           # per project
MAX_LIVE = 2             # runs at once per project
ROLES = ("precon_manager", "estimator", "lead")   # main._ASSISTANT_ROLES: the seats that run AI takeoff

# The eight steps, as the person reads them while the run works (procedures.engine step names).
STAGES = (("sheets", "Choosing the sheets"), ("scale", "Checking each sheet's scale"),
          ("scope", "Reading the schedules and legends"), ("measure", "Measuring the drawings"),
          ("assign", "Matching each item to a condition"), ("quantities", "Totalling the quantities"),
          ("reconcile", "Checking against the documents"), ("propose", "Adding the suggestions for your review"))
_STEP_STATE = {"done": "done", "partial": "done", "differences": "done", "empty": "done", "dry_run": "done",
               "nothing_measured": "done", "skipped": "skipped", "failed": "failed", "needs_scale": "waiting",
               "still_running": "active"}
# Trades shown first in the picker (the rest follow by label).
ORDER = ("floors", "walls", "ceilings", "paint", "framing", "doors_windows", "electrical", "plumbing_fixtures",
         "fire_alarm", "roofing")
MEASURE_TOOLS = {"floor_takeoff", "wall_finish_takeoff", "ceiling_takeoff", "framing_takeoff", "count_takeoff",
                 "trade_takeoff", "roof_takeoff", "electrical_takeoff", "painter_trim_takeoff", "symbol_sweep",
                 "propose_symbol_count", "measure_systems", "list_systems"}

_LIVE: dict = {}         # run_id -> {"stop": Event, "project_id"}
_GUARD = threading.Lock()
_FILES = threading.Lock()


# ── storage ─────────────────────────────────────────────────────────────────

def _dir(project_id: str) -> Path:
    return Path(config.WORKSPACE_DIR) / "ai_takeoff" / project_id


def _path(project_id: str, run_id: str) -> Path:
    if not re.fullmatch(r"ait_[a-f0-9]{12}", run_id or ""):
        raise HTTPException(404, "no such run")
    return _dir(project_id) / f"{run_id}.json"


def _save(rec: dict) -> None:
    with _FILES:
        d = _dir(rec["project_id"])
        d.mkdir(parents=True, exist_ok=True)
        tmp = d / f".{rec['id']}.tmp"
        tmp.write_text(json.dumps(rec, default=str))
        durable.replace(tmp, d / f"{rec['id']}.json")
        runs = sorted(d.glob("ait_*.json"), key=lambda p: p.stat().st_mtime, reverse=True)
        for old in runs[KEEP_RUNS:]:
            if old.stem not in _LIVE:
                old.unlink(missing_ok=True)


def _load(project_id: str, run_id: str) -> dict:
    p = _path(project_id, run_id)
    # Whether the run is live is read BEFORE its file: a run leaves _LIVE only after its final record is saved, so one
    # that was not live then is on disk as it ended. Read after, a poll landing as the run finished read the file's
    # "running", then found the run gone and called a finished takeoff "interrupted" (integration 2026-11-20, xdist).
    live = run_id in _LIVE
    try:
        rec = json.loads(p.read_text())
    except (OSError, ValueError):
        raise HTTPException(404, "no such run") from None
    if rec.get("state") == "running" and not live:
        # the server restarted under it: what it did is on the canvas, its outcome is unknown
        rec = _settle(rec, "interrupted")
    return rec


def _settle(rec: dict, state: str) -> dict:
    """A run that ended without a result: every step still working or not started reads as unknown, never done."""
    rec = {**rec, "state": state, "finished_at": rec.get("finished_at") or time.time()}
    rec["stages"] = [{**s, "state": "unknown"} if s["state"] in ("active", "pending") else s for s in rec["stages"]]
    rec["sheet_states"] = {k: ("unknown" if v in ("queued", "measuring") else v) for k, v in rec["sheet_states"].items()}
    return rec


# ── access ──────────────────────────────────────────────────────────────────

def _project(project_id: str, request: Request, *, write: bool = False) -> dict:
    from project_access import can_access
    if not store.is_safe_id(project_id or "") or store.get_project(project_id) is None:
        raise HTTPException(404, "project not found")
    u = current_user(request)
    if not can_access(project_id, u, "edit" if write else "read"):
        raise HTTPException(403, "you don't have access to this project")
    if write:
        if u.get("role") not in ROLES:
            raise HTTPException(403, {"code": "forbidden", "message": "AI takeoff runs from an estimator's seat."})
        if is_read_only(u):
            raise HTTPException(403, {"code": "forbidden", "message": "The read-only seat can't run AI takeoff."})
    return u


def _record(project_id: str):
    """The project record as saved (a read: the launcher never rebuilds it; the run itself refreshes what is stale)."""
    from procedures.record_view import RecordView
    from project_record import storage
    try:
        return RecordView(storage.load(store.PROJECTS_DIR / project_id))
    except Exception:   # noqa: BLE001 - an unreadable record reads as not ready
        log.warning("ai takeoff: record unreadable for %s", project_id, exc_info=True)
        return RecordView(None)


def _norm(sheet: str) -> str:
    return str(sheet or "").removesuffix("#1")


# ── scope ───────────────────────────────────────────────────────────────────

def _trade_sheets(spec, rec) -> list[dict]:
    from procedures.engine import sheet_ok
    from procedures.record_view import RecordView
    out = []
    for s in rec.sheets():
        if sheet_ok(spec, s)[0]:
            out.append({"sheet_id": s["key"], "label": s["facts"].get("number") or s["key"],
                        "title": (RecordView.titles(s) or [""])[0][:80], "levels": s["facts"].get("levels") or []})
    return out


def _trades(rec, project: dict | None = None) -> list[dict]:
    """Every trade this plan set has sheets for. `mine` marks the project's own trades (trade_catalog.procedure_selected):
    the launcher opens on those and lists the rest behind "All trades" (owner 2026-10-31: "we pull all the schedules, but
    that's why we have filters"; no other trade's takeoff is offered unasked)."""
    from procedures.trades import REGISTRY
    import trade_catalog
    rows = []
    for spec in REGISTRY.values():
        sheets = _trade_sheets(spec, rec)
        if not sheets:
            continue
        rows.append({"trade": spec.name, "label": spec.label[0].upper() + spec.label[1:], "sheets": sheets,
                     "job_wide": bool(spec.job_wide), "needs_scale": bool(spec.needs_scale),
                     "measure_kind": spec.measure_kind or "",
                     "mine": project is None or trade_catalog.procedure_selected(spec.name, project)})
    rank = {name: i for i, name in enumerate(ORDER)}
    return sorted(rows, key=lambda r: (not r["mine"], rank.get(r["trade"], len(ORDER)), r["label"]))


def _why_none(rec) -> str:
    """Why no trade's AI takeoff reads any sheet of the set, and what to do (live test 2026-12-14: "None of these sheets is a
    plan an AI takeoff reads yet" gave no reason and no next step): what the sheets are, read from their types and titles."""
    from collections import Counter
    from project_record.sheets import sheet_type
    sheets = rec.sheets()
    if not sheets:
        return "No sheets of this set have been read yet. Upload the plan set, or wait for the reading to finish."
    untitled, kinds = 0, Counter()
    for s in sheets:
        f = s.get("facts") or {}
        titles = rec.titles(s)
        if not titles:
            untitled += 1
        kind = sheet_type(f.get("sheet_type") or "", *titles) if f.get("sheet_type") else ""
        if kind:
            kinds[kind.replace("_", " ")] += 1
    n = len(sheets)
    if untitled == n:
        what = f"no sheet title could be read on {'the sheet' if n == 1 else f'any of the {n} sheets'} (a scan or a title-less set)"
    elif kinds:
        top = ", ".join(f"{c} {k}" for k, c in kinds.most_common(3))
        what = f"the {'sheet is' if n == 1 else f'{n} sheets are'} {top}, not floor, ceiling, roof or MEP plans"
    else:
        what = f"the titles read on {'the sheet' if n == 1 else f'the {n} sheets'} do not name a plan"
    return (f"No AI takeoff reads these sheets yet: {what}. Open a plan sheet on the canvas and run AI takeoff there, or check "
            "the sheet titles under Documents; a takeoff can still be measured by hand.")


@router.get("/api/projects/{project_id}/ai-takeoff/scope")
def scope(project_id: str, request: Request, _: None = Depends(require_auth)) -> dict:
    """The trades this plan set has sheets for, each with those sheets. Nothing runs."""
    _project(project_id, request)
    rec = _record(project_id)
    if not rec.ready:
        import plan_reading
        plan_reading.require()   # the plans are read by the Plan Indexer: locked → 402, never "wait for reading" (B41)
        return {"ready": False, "why": "The plans aren't read yet. AI takeoff starts once reading finishes.", "trades": []}
    trades = _trades(rec, store.get_project(project_id) or {})
    return {"ready": True, "trades": trades, "max_sheets": MAX_SHEETS, **({} if trades else {"why_none": _why_none(rec)})}


class _ScopePlatform:
    """Reads only: what build_scope needs to name the codes a run would cover, without writing a condition."""

    def __init__(self, project_id: str):
        from procedures.platform import ServerPlatform
        self._inner = ServerPlatform(project_id, None)

    def canvas(self):
        return self._inner.canvas()

    def package_id(self, trade):
        return ""


@router.get("/api/projects/{project_id}/ai-takeoff/preview")
def preview(project_id: str, request: Request, trade: str = Query(..., max_length=80),
            sheets: str = Query("", max_length=4000), _: None = Depends(require_auth)) -> dict:
    """What a run of `trade` on `sheets` would cover, before it starts: the codes in scope (from the schedules, legends
    and specs), and each sheet's scale (a sheet with none stops the run and asks, never a guess). Nothing is written."""
    _project(project_id, request)
    from procedures import engine
    from procedures.trades import resolve
    spec = resolve(trade)
    if spec is None:
        raise HTTPException(404, "There is no AI takeoff for that trade yet.")
    rec = _record(project_id)
    if not rec.ready:
        import plan_reading
        plan_reading.require()   # B41: without the Plan Indexer the run is locked (402), not a wait that never ends
        raise HTTPException(409, "The plans aren't read yet.")
    keys = [s for s in sheets.split(",") if s][:MAX_SHEETS]
    run = engine.Run(project_id, spec, _ScopePlatform(project_id), {"propose": False}, keys)
    run.record = rec
    run.sheets = [s["key"] for s in (rec.sheet(k) for k in keys) if s]
    try:
        engine.build_scope(run)
    except Exception:   # noqa: BLE001 - a preview never fails the launcher; it says what it could not read
        log.warning("ai takeoff preview: scope for %s on %s failed", trade, project_id, exc_info=True)
        run.scope = {}
    codes = sorted(({"code": i["label"], "description": (i.get("description") or "")[:80], "used_here": bool(i.get("used_here")),
                     "has_condition": bool(i.get("condition_id"))} for i in run.scope.values()),
                   key=lambda c: (not c["used_here"], c["code"]))
    by_sheet = []
    for k in run.sheets:
        row = {"sheet_id": k, "label": rec.sheet_label(k)}
        if spec.needs_scale:
            import floor_auto
            row["scale"] = "missing" if floor_auto.scale_missing(project_id, k) else "set"
        by_sheet.append(row)
    return {"trade": spec.name, "label": spec.label[0].upper() + spec.label[1:], "job_wide": bool(spec.job_wide),
            "needs_scale": bool(spec.needs_scale), "codes": codes[:40], "code_count": len(codes), "sheets": by_sheet,
            "unknown_sheets": [k for k in keys if rec.sheet(k) is None]}


# ── a run ───────────────────────────────────────────────────────────────────

class StartBody(BaseModel):
    trade: str = Field(..., min_length=1, max_length=80)
    sheets: list[str] = Field(..., min_length=1, max_length=MAX_SHEETS)
    # the person's OK for a paid model read, from the launcher's confirm button: models_ok with max_usd, the price the
    # confirm showed (a run that would cost more than that asks again; nothing is charged past it)
    models_ok: bool = False
    max_usd: float | None = Field(default=None, ge=0, le=10000)
    # "Read again": the sheet's stored model read is not reused; the model reads it fresh (paid, so models_ok is required)
    read_again: bool = False


class _Tracked:
    """The run's platform with an eye on which sheet the measure step is reading (per-sheet progress); everything else
    is the server platform itself."""

    def __init__(self, inner, mark):
        self._inner, self._mark = inner, mark

    def __getattr__(self, name):
        return getattr(self._inner, name)

    def tool(self, name, args):
        sheet = (args or {}).get("sheet_id") if isinstance(args, dict) else None
        tracked = bool(sheet) and name in MEASURE_TOOLS
        if tracked:
            self._mark(sheet, "measuring")
        res = self._inner.tool(name, args)
        if tracked and not (isinstance(res, dict) and res.get("status") in ("running", "queued")):
            self._mark(sheet, "measured")
        return res


def _new_record(project_id, run_id, spec, sheets, rec, user) -> dict:
    return {"id": run_id, "project_id": project_id, "trade": spec.name, "label": spec.label[0].upper() + spec.label[1:],
            "sheets": [{"sheet_id": s, "label": rec.sheet_label(s)} for s in sheets], "state": "running",
            "started_at": time.time(), "by": user.get("name", ""), "stages": [
                {"name": n, "label": label, "state": "active" if i == 0 else "pending"} for i, (n, label) in enumerate(STAGES)],
            "sheet_states": {s: "queued" for s in sheets}, "waited_s": 0, "result": None, "text": ""}


def _progress(rec: dict, e: dict) -> bool:
    """Fold one engine progress event into the run record; True when it changed what the card shows."""
    names = [s["name"] for s in rec["stages"]]
    stage = e.get("stage")
    if stage not in names:
        return False
    i = names.index(stage)
    if e.get("state") == "running":       # the measure tool still reading (polled inside the run's wait cap)
        rec["waited_s"] = e.get("waited_s", 0)
        rec["stages"][i]["state"] = "active"
        return True
    if e.get("state") != "done":
        return False
    rec["stages"][i]["state"] = _STEP_STATE.get(e.get("status"), "done")
    if e.get("status") not in ("needs_scale", "failed", "still_running") and i + 1 < len(rec["stages"]):
        rec["stages"][i + 1]["state"] = "active"
    if stage == "scope":
        for k, v in rec["sheet_states"].items():
            if v == "queued":
                rec["sheet_states"][k] = "measuring" if rec.get("job_wide") else "queued"
    if stage == "measure":
        for k, v in rec["sheet_states"].items():
            if v in ("queued", "measuring"):
                rec["sheet_states"][k] = "measured"
    return True


def _finish(rec: dict, receipt: dict) -> dict:
    from procedures import receipt as receipt_mod
    status = receipt.get("status")
    result = receipt_mod.view(receipt)
    rec = {**rec, "result": result, "text": receipt.get("text", ""), "finished_at": time.time(),
           "state": "done" if status in ("done", "none_proposed") else status or "failed"}
    s1 = next((s for s in receipt.get("steps") or [] if s.get("step") == 1), {})
    for row in (s1.get("facts") or {}).get("rejected") or []:
        rec["sheet_states"][row.get("sheet")] = "not used"
    s2 = next((s for s in receipt.get("steps") or [] if s.get("step") == 2), {})
    for k, st in ((s2.get("facts") or {}).get("by_sheet") or {}).items():
        if (st or {}).get("state") == "missing":
            rec["sheet_states"][k] = "needs scale"
    done_states = {"done": "done", "none_proposed": "done"}
    if status in done_states:
        rec["sheet_states"] = {k: ("done" if v in ("measured", "measuring", "queued") else v) for k, v in rec["sheet_states"].items()}
    if rec["state"] not in ("done",):
        rec = _settle(rec, rec["state"]) if rec["state"] in ("stopped", "failed") else rec
    return rec


def _announce(rec: dict, user: dict) -> None:
    """The bell (where the workspace keeps team storage): the run finished, with a link back to its card."""
    try:
        import job_alerts
        from urllib.parse import quote
        person = job_alerts.person_key(user)
        if not person:
            return
        first = (rec.get("sheets") or [{}])[0].get("sheet_id") or ""
        result = rec.get("result") or {}
        title = (f"AI takeoff finished: {rec['label']}, {result.get('summary', '')}" if rec["state"] == "done"
                 else f"AI takeoff {rec['state'].replace('_', ' ')}: {rec['label']}")
        href = (f"/projects/{quote(rec['project_id'], safe='')}/canvas?sheet={quote(first, safe='')}"
                f"&ai_run={rec['id']}")
        job_alerts._bell(person, rec["project_id"], f"ai_takeoff:{rec['id']}", title[:200], href)
    except Exception:   # noqa: BLE001 - the bell is a courtesy; the card has the result
        log.warning("ai takeoff: bell failed", exc_info=True)


def _hands(project_id: str, user: dict, sheets: list, base_url: str, stop: threading.Event):
    """The run's platform and what ends it: the server platform calling the agent routes with a turn token for this
    person, limited to the chosen sheets (tests swap in a stub platform here)."""
    import agent_tokens
    import floor_auto
    from procedures.platform import ServerPlatform
    loop = floor_auto.Loopback(project_id, user.get("name", ""), sheets, base_url)
    agent_tokens.lock_turn_sheets(loop.token, sheets)       # the floor areas land only on the chosen sheets
    agent_tokens.watch_stop(loop.token, stop.is_set)        # Stop ends the tools' writes too
    return ServerPlatform(project_id, loop), {}, loop.close


def _work(run_id: str, project_id: str, spec, sheets: list, user: dict, base_url: str, stop: threading.Event,
          approve: dict | None = None):
    from procedures import engine
    rec = json.loads(_path(project_id, run_id).read_text())
    lock = threading.Lock()

    def mark(sheet, state):
        key = next((k for k in rec["sheet_states"] if _norm(k) == _norm(sheet)), None)
        if key is None:
            return
        with lock:
            if rec["sheet_states"].get(key) != state:
                rec["sheet_states"][key] = state
                if state == "measuring":
                    for k, v in rec["sheet_states"].items():
                        if k != key and v == "measuring" and not rec.get("job_wide"):
                            rec["sheet_states"][k] = "measured"
                _save(rec)

    def progress(e):
        with lock:
            if _progress(rec, e):
                _save(rec)
    close = None
    try:
        inner, extra, close = _hands(project_id, user, sheets, base_url, stop)
        try:   # the company's auto-approve per sheet (with a card on file the card is the OK: agent_core.settings)
            from agent_core import settings as agent_settings
            auto = {"auto_usd": float(agent_settings.auto_approve_usd())}
        except Exception:  # noqa: BLE001 - not known: the launcher's confirm asks
            auto = {}
        receipt = engine.run(project_id, spec, sheets, user.get("name"),
                             {**extra, **auto, **(approve or {}), "platform": _Tracked(inner, mark), "should_stop": stop.is_set,
                              "on_progress": progress, "strict_sheets": True})
    except Exception:   # noqa: BLE001 - the card says the run failed; the log keeps why
        log.warning("ai takeoff %s on %s failed", run_id, project_id, exc_info=True)
        receipt = {"procedure": spec.name, "label": spec.label, "status": "failed", "steps": [], "sheets": rec["sheets"],
                   "errors": [{"why": "the takeoff could not start on the server"}], "refused": []}
        from procedures import receipt as receipt_mod
        receipt["next_actions"] = receipt_mod.next_actions(receipt)
        receipt["text"] = receipt_mod.render(receipt)
    finally:
        if close is not None:
            close()
    final = None
    try:
        with lock:
            final = _finish(rec, receipt)
            _save(final)
    except Exception:   # noqa: BLE001 - the card must still settle: it reads failed, never "running" forever
        log.warning("ai takeoff %s: saving the result failed", run_id, exc_info=True)
        final = _settle(rec, "failed")
        try:
            _save(final)
        except Exception:   # noqa: BLE001
            pass
    finally:
        with _GUARD:
            _LIVE.pop(run_id, None)
    if final is not None:
        _announce(final, user)


def _public(rec: dict) -> dict:
    keep = ("id", "project_id", "trade", "label", "sheets", "state", "started_at", "finished_at", "by", "stages",
            "sheet_states", "waited_s", "result", "text", "job_wide")
    out = {k: rec.get(k) for k in keep if k in rec}
    end = rec.get("finished_at") or time.time()
    out["elapsed_s"] = round(max(0.0, end - float(rec.get("started_at") or end)), 1)
    return out


@router.post("/api/projects/{project_id}/ai-takeoff")
def start(project_id: str, body: StartBody, request: Request, _: None = Depends(require_auth)) -> dict:
    """Start the trade's takeoff on exactly these sheets. The same trade on the same sheets while one runs joins it."""
    u = _project(project_id, request, write=True)
    from procedures.engine import sheet_ok
    from procedures.trades import resolve
    import agent_tools
    spec = resolve(body.trade)
    if spec is None:
        raise HTTPException(404, "There is no AI takeoff for that trade yet.")
    rec = _record(project_id)
    if not rec.ready:
        import plan_reading
        plan_reading.require()   # B41: without the Plan Indexer the run is locked (402), not a wait that never ends
        raise HTTPException(409, "The plans aren't read yet. AI takeoff starts once reading finishes.")
    sheets, bad = [], []
    for key in dict.fromkeys(s.strip() for s in body.sheets if s and s.strip()):
        s = rec.sheet(key)
        # the person picked these sheets (sheet_ok asked): a plan whose only title read is "KEY NOTES" runs, one titled
        # as something else (an elevation for floors) is still refused (live 2026-12-04: A1.0 refused for framing)
        ok, why = sheet_ok(spec, s, asked=True) if s else (False, "this plan set has no such sheet")
        if s and s["facts"].get("superseded_by"):
            ok, why = False, f"it is superseded by {s['facts']['superseded_by']}"
        (sheets.append(s["key"]) if ok else bad.append(f"{rec.sheet_label(key)}: {why}"))
    if bad:
        raise HTTPException(422, "Not a sheet for this trade — " + "; ".join(bad[:3]))
    if not sheets:
        raise HTTPException(422, "Choose at least one sheet.")
    with _GUARD:
        for rid, live in _LIVE.items():
            if live["project_id"] == project_id and live["trade"] == spec.name and sorted(live["sheets"]) == sorted(sheets):
                return {**_public(_load(project_id, rid)), "joined": True}
        if sum(1 for live in _LIVE.values() if live["project_id"] == project_id) >= MAX_LIVE:
            raise HTTPException(429, f"{MAX_LIVE} AI takeoffs are already running on this project. Wait for one to finish.")
        run_id = "ait_" + secrets.token_hex(6)
        stop = threading.Event()
        _LIVE[run_id] = {"stop": stop, "project_id": project_id, "trade": spec.name, "sheets": list(sheets)}
    record = _new_record(project_id, run_id, spec, sheets, rec, u)
    record["job_wide"] = bool(spec.job_wide)
    _save(record)
    user = {k: u.get(k) for k in ("name", "email", "user_id", "role")}
    base = agent_tools.self_base_url(request)
    try:
        approve = ({"models_ok": True, **({"approved_usd": float(body.max_usd)} if body.max_usd is not None else {})}
                   if body.models_ok else {})
        if body.read_again and body.models_ok:
            approve["read_again"] = True
        threading.Thread(target=_work, args=(run_id, project_id, spec, sheets, user, base, stop, approve),
                         name=f"ai-takeoff-{run_id}", daemon=True).start()
    except Exception:
        with _GUARD:
            _LIVE.pop(run_id, None)
        _save(_settle(record, "failed"))
        raise HTTPException(503, "The takeoff could not start. Nothing ran; try again.") from None
    return _public(record)


@router.get("/api/projects/{project_id}/ai-takeoff/runs")
def runs(project_id: str, request: Request, limit: int = Query(10, ge=1, le=KEEP_RUNS),
         _: None = Depends(require_auth)) -> dict:
    _project(project_id, request)
    d = _dir(project_id)
    files = sorted(d.glob("ait_*.json"), key=lambda p: p.stat().st_mtime, reverse=True)[:limit] if d.exists() else []
    out = []
    for f in files:
        try:
            out.append(_public(_load(project_id, f.stem)))
        except HTTPException:
            continue
    return {"runs": out}


@router.get("/api/projects/{project_id}/ai-takeoff/runs/{run_id}")
def run_status(project_id: str, run_id: str, request: Request, _: None = Depends(require_auth)) -> dict:
    _project(project_id, request)
    return _public(_load(project_id, run_id))


@router.post("/api/projects/{project_id}/ai-takeoff/runs/{run_id}/stop")
def stop_run(project_id: str, run_id: str, request: Request, _: None = Depends(require_auth)) -> dict:
    _project(project_id, request, write=True)
    rec = _load(project_id, run_id)
    live = _LIVE.get(run_id)
    if live and live["project_id"] == project_id:
        live["stop"].set()
        return {**_public(rec), "stopping": True}
    return {**_public(rec), "stopping": False}


# ── kept vs suggested, live ─────────────────────────────────────────────────

_ROLE_UNIT = {"count": ("EA", "count"), "linear": ("LF", "length_lf"), "length": ("LF", "length_lf"),
              "base": ("LF", "length_lf"), "transition": ("LF", "length_lf"), "perimeter": ("LF", "length_lf")}


def _shape_qty(s: dict) -> tuple[str, float]:
    c = s.get("computed") or {}
    role = str(s.get("measure_role") or "")
    if role == "count" or len(s.get("verts_norm") or []) == 1:
        return "EA", float(c.get("count") or 1)
    unit, key = _ROLE_UNIT.get(role, ("SF", "area_sf"))
    if unit == "LF":
        # the canvas stores a run's length as perimeter_lf (what planLf / runLf and the estimate read): without it every
        # kept run tallied 0 LF (real-set check 2026-11-21: edge forms 195 LF read "kept 0 LF")
        v = c.get("length_lf") or c.get("lf") or c.get("net_lf") or c.get("perimeter_lf") or 0
    else:
        v = c.get("area_sf") or c.get("sf") or 0
        if role == "deduct":
            v = -float(v or 0)    # a cutout takes its area off the condition, as the canvas totals do
    return unit, float(v or 0)


def tally(ann: dict, sheets: list[str]) -> list[dict]:
    """Per condition and unit on these sheets: what is kept (reviewed) and what is still suggested."""
    keys = {_norm(s) for s in sheets}
    conds = {c.get("id"): c for c in ann.get("conditions") or [] if isinstance(c, dict)}
    rows: dict = {}
    for s in ann.get("shapes") or []:
        if not isinstance(s, dict) or _norm(s.get("sheet_id")) not in keys or s.get("deduct"):
            continue
        cid = s.get("condition_id") or ""
        unit, q = _shape_qty(s)
        c = conds.get(cid) or {}
        row = rows.setdefault((cid, unit), {"condition_id": cid, "tag": c.get("finish_tag") or c.get("tag") or c.get("name") or "",
                                            "unit": unit, "kept": 0.0, "suggested": 0.0, "kept_n": 0, "suggested_n": 0})
        if (s.get("origin") or {}).get("reviewed") is False:
            row["suggested"] += q
            row["suggested_n"] += 1
        else:
            row["kept"] += q
            row["kept_n"] += 1
    return [{**r, "kept": round(r["kept"], 2), "suggested": round(r["suggested"], 2)} for r in rows.values()]


@router.get("/api/projects/{project_id}/ai-takeoff/tally")
def tally_route(project_id: str, request: Request, sheets: str = Query(..., max_length=4000),
                _: None = Depends(require_auth)) -> dict:
    _project(project_id, request)
    import main
    with main.project_write_lock(project_id), main._ANN_LOCK:
        ann = main._read_annotations(project_id)
    return {"conditions": tally(ann, [s for s in sheets.split(",") if s][:MAX_SHEETS * 4])}
