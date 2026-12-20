"""Background document jobs with durable claims in file and Postgres storage.

Generation reads large image-heavy PDFs through Claude and can take minutes, so
it must not block the request. POST /parse starts a daemon thread and returns
immediately; the frontend polls /parse-status. PDF jobs use a persistent queue,
source bindings and completed extraction checkpoints. Other local callbacks
retain their existing thread runner. A desktop notification fires on completion
or failure.
"""
from __future__ import annotations


import logging
import os
import threading
from contextlib import contextmanager
from datetime import datetime, timezone

import notify
import store
from deps import actor_fields
from project_lock import project_write_lock

log = logging.getLogger(__name__)

# project_id -> {state, message, started, finished}
JOBS: dict[str, dict] = {}


def _now() -> str:
    return datetime.now(timezone.utc).isoformat()

def _customer_error(project_id: str, e: Exception) -> str:
    """What the person reads when a job stops: plain words, never an exception class or a provider's JSON (QA
    2026-10-27: "RateLimitError: Error code: 429 - {'type': 'error', ...}" and "ContractViolation: arguments.sheets ..."
    on the project page). The full error goes to the server log with the project."""
    log.warning("job failed for %s: %s: %s", project_id, type(e).__name__, str(e)[:500])
    text = str(e)
    if getattr(e, "status_code", None) == 429 or "too_many_requests" in text:
        return "The AI service was busy and the job stopped. Try again in a minute."
    if "credits" in text.lower() and ("exhausted" in text.lower() or "used" in text.lower()):
        return "The workspace is out of AI credits. An admin can check Billing."
    if type(e).__name__ == "ContractViolation":
        return "The reader returned a draft it could not check, so nothing was published. Try again."
    if isinstance(e, TimeoutError) or "timed out" in text.lower():
        return "The read took too long and stopped. Try again with fewer pages."
    detail = getattr(e, "detail", None)
    if isinstance(detail, str) and detail and len(detail) < 200:
        return detail
    return "Something went wrong on our side and the job stopped. Try again; if it keeps happening, tell support."



# A drawing read on a model that reads text only (the company's chosen model, when the extraction model is not in its My
# models): the job stops before any request is sent. Said in plain words with where to fix it; the page offers the model
# picker (Library > Account & AI) instead of a "Try again" that would fail the same way (live test 2026-12-14: a raw
# "UnsupportedCapability ... Choose a model that reads images in Settings", and the sidebar has no Settings).
NEEDS_IMAGE_MODEL = "needs_image_model"
IMAGE_MODEL_MESSAGE = ("Your company's AI model reads text only, so it can't read drawing pages. Nothing was sent or charged. "
                       "Choose a model that reads images in Library > Account & AI, then read the pages again.")
MODEL_PICKER_PATH = "/library#account-ai"


def _error_message(error: Exception) -> str:
    """What a failed document read records: the plain words for a text-only model, else the error as before."""
    from agent_runtime.cerebras_provider import UnsupportedCapability
    if isinstance(error, UnsupportedCapability):
        log.warning("document read stopped: %s", str(error)[:300])
        return IMAGE_MODEL_MESSAGE
    return f"{type(error).__name__}: {str(error)[:240]}"


def _coded(record: dict) -> dict:
    """A job record with ``code`` (and where to fix it) when it stopped on a text-only model. Only the message survives the
    background queue, so the code is read back from it."""
    if isinstance(record, dict) and record.get("state") == "error" and record.get("message") == IMAGE_MODEL_MESSAGE:
        return {**record, "code": NEEDS_IMAGE_MODEL, "retry": False, "fix_path": MODEL_PICKER_PATH}
    return record


def status(project_id: str) -> dict:
    return _coded(_status(project_id))


def _status(project_id: str) -> dict:
    if (store.get_project(project_id) or {}).get("document_reading_mode") == "index":
        return _index_status(project_id)
    import background_jobs
    if background_jobs.local_enabled():
        saved = background_jobs.status(project_id)
        if saved:
            transient = JOBS.get(project_id)
            if (transient and transient.get('kind') == 'transcribe' and transient.get('started')
                    and transient['started'] > (saved.get('started') or '')):
                return transient
            return saved
    from collab.config import enabled
    if enabled():
        from collab.team_gate import team
        shared_status = team("job_queue").status
        return shared_status(project_id)
    return JOBS.get(project_id, {"state": "idle", "message": "", "started": None, "finished": None})


def _set_status(project_id, record):
    import background_jobs
    if background_jobs.CURRENT.get():
        if record.get('state') in ('done', 'error'):
            background_jobs.CURRENT.get()['terminal_result'] = record
            background_jobs.update(project_id, {'state': 'running', 'message': record.get('message', '')})
        else:
            background_jobs.update(project_id, record)
        return
    from collab.config import enabled
    if not enabled():
        JOBS[project_id] = record
        return
    from collab.team_gate import team
    CURRENT_JOB = team("job_queue").CURRENT_JOB
    update = team("job_queue").update
    if CURRENT_JOB.get():
        job=CURRENT_JOB.get()
        if record.get("state") in ("done","error"):
            job["terminal_result"]=record
            update(project_id,{"state":"running","message":record.get("message","")})
        else: update(project_id, record)
    else:
        JOBS[project_id] = record


def _progress(project_id, message):
    import background_jobs
    if background_jobs.CURRENT.get():
        background_jobs.update(project_id, {'state': 'running', 'message': message})
        return
    from collab.config import enabled
    if enabled():
        from collab.team_gate import team
        update = team("job_queue").update
        update(project_id, {"state":"running", "message":message})
    else:
        JOBS[project_id]["message"] = message
def _index_status(project_id: str) -> dict:
    import plan_index
    coverage = plan_index.summary(project_id, sheets=False)
    state = "done" if coverage["state"] == "ready" else "running" if coverage["state"] == "indexing" else "error"
    record = store.get_project(project_id) or {}
    unsupported = [row["name"] for row in record.get("source_files") or []
                   if isinstance(row, dict) and row.get("name") and row.get("kind") != "attachment"
                   and not row["name"].lower().endswith(".pdf")]
    scanned = len(coverage.get("scanned_pages") or [])
    native_complete = state == "done" and bool(coverage.get("files")) and not unsupported and not scanned \
        and all(row.get("indexed") and not row.get("error") for row in coverage["files"])
    return {"mode": "index", "state": state, "started": None, "finished": None,
            "message": f"Native-text index: {coverage.get('pages_indexed', 0)} PDF pages indexed; {scanned} page(s) have no native text. "
                       "Scanned pages need separate reading; no trade model was generated.",
            "coverage": {**coverage, "unsupported_sources": unsupported}, "native_text_complete": native_complete,
            "trade_model_generated": False, "verification": "not_graded"}


def hurry_index(project_id: str, *, stale: bool = False) -> bool:
    """Read this project's plans next: its queued index pass moves to the front (background_jobs.prioritize). Called
    when a person opens the project or starts an assistant turn in it (a cheap reorder of a job already queued, as a
    boot re-read queues every stale project), and with ``stale=True`` where the index is known to be out of date (the
    plan-index read, floor_takeoff's index_reading), which also queues it. Never raises; True when it was moved."""
    import background_jobs
    try:
        if not background_jobs.local_enabled() or not store.is_safe_id(project_id):
            return False   # the collab queue keeps its own order
        moved = background_jobs.prioritize(project_id, "_run_index")
        if moved or not stale:
            return moved
        import plan_index
        record = store.get_project(project_id)
        if not record or record.get("archived") or not plan_index.is_stale(store.PROJECTS_DIR / project_id, record):
            return False
        return plan_index.schedule(project_id) and background_jobs.prioritize(project_id, "_run_index")
    except Exception:   # noqa: BLE001 - a reorder must never fail the request that asked for it
        log.warning("index reorder failed for %s", project_id, exc_info=True)
        return False


def start_index(project_id: str) -> dict:
    """Reuse the deterministic source index, without any AI/extraction engine."""
    import plan_index
    with project_write_lock(project_id):
        existing = JOBS.get(project_id)
        if existing and existing.get("state") == "running":
            raise RuntimeError("Document extraction is already running; check its status")
        if not plan_index.schedule(project_id):
            raise RuntimeError("This host cannot index documents; native text reads remain available")
        store.update_project(project_id, document_reading_mode="index")
    return _index_status(project_id)


def _check_cost_caps(project_id: str) -> None:
    """Raise RuntimeError(429-style) if today's AI spend has already hit the cap.
    Generous defaults so normal usage never trips this; override via SPLINE_AI_*_USD_CAP."""
    import ai_log
    import config

    recs = ai_log.read_recent(days=1)
    daily = sum(ai_log.record_cost(r) for r in recs)
    if daily >= config.AI_DAILY_USD_CAP:
        raise RuntimeError(
            f"Daily AI cost cap reached (${daily:.2f} ≥ ${config.AI_DAILY_USD_CAP:.2f}). "
            f"Raise SPLINE_AI_DAILY_USD_CAP on the host or wait for rolling window to clear."
        )
    proj = sum(
        ai_log.record_cost(r)
        for r in recs if r.get("project_id") == project_id
    )
    if proj >= config.AI_PROJECT_USD_CAP:
        raise RuntimeError(
            f"This project has hit its 24h AI cost cap (${proj:.2f} ≥ ${config.AI_PROJECT_USD_CAP:.2f}). "
            f"Raise SPLINE_AI_PROJECT_USD_CAP or wait for rolling window to clear."
        )


@contextmanager
def _parse_ticket(project_id, sha="", sheets=None):
    import parse_admission
    ticket = parse_admission.reserve(project_id, sha, **({"sheets": sheets} if sheets is not None else {}))
    try:
        yield ticket
    except BaseException:
        if ticket is not None:
            ticket.close()
        raise


def _launch_parse(target, project_id, ticket, *args):
    # Durable queues serialize the module-level handler, not a closure holding
    # an open file descriptor. Trial page admission is already persisted.
    try:
        _launch(target, project_id, *args)
    finally:
        if ticket is not None:
            ticket.close()
    return


def _launch(target, project_id: str, *args) -> None:
    from collab.config import enabled
    import background_jobs

    if background_jobs.local_enabled() and target.__name__ in background_jobs.KINDS:
        from modules.estimator_guide import pipeline
        base_rev = (pipeline.model_revision(project_id) or {}).get('rev', 0) if enabled() else 0
        try:
            return background_jobs.enqueue(target, project_id, args, JOBS.get(project_id, {}), base_rev=base_rev, wake=True)
        except Exception:
            if target.__name__=='_run_spec_index':raise
            JOBS[project_id] = {'state': 'error', 'message': 'Document read could not be queued.',
                                'started': JOBS.get(project_id, {}).get('started'), 'finished': _now()}
            store.update_project(project_id, status='error')
            raise
        return

    if not enabled():
        threading.Thread(target=target, args=(project_id, *args), daemon=True).start()
        return
    from modules.estimator_guide import pipeline

    base_rev = (pipeline.model_revision(project_id) or {}).get("rev", 0)
    from collab.team_gate import team
    enqueue = team("job_queue").enqueue
    KINDS = team("job_queue").KINDS
    ACTION_LEASE = team("leases").ACTION_LEASE
    if target.__name__ in KINDS:
        try:
            return enqueue(target, project_id, args, base_rev, ACTION_LEASE.get(), JOBS.get(project_id, {}))
        except Exception:
            if target.__name__=='_run_spec_index':raise
            JOBS[project_id] = {'state': 'error', 'message': 'Document read could not be queued.',
                               'started': JOBS.get(project_id, {}).get('started'), 'finished': _now()}
            store.update_project(project_id, status='error')
            raise
        return
    # Other internal, non-document callbacks retain the existing lease-aware
    # thread runner. They are never serialized as arbitrary durable callables.
    from collab.team_gate import team
    run_job = team("leases").run_job
    from collab.context import ACTOR
    import copy
    actor = copy.deepcopy(ACTOR.get())
    if actor and actor.get('actor_kind') == 'agent':
        actor['proposal_ids'] = []
        actor['pencil_state'] = {'estimate_write': False}
    lease = ACTION_LEASE.get()
    if lease:
        threading.Thread(target=run_job, args=(lease, _run_versioned, target, project_id, args, base_rev, actor), daemon=True).start()
        lease['handoff'] = True
    else:
        threading.Thread(target=_run_versioned, args=(target, project_id, args, base_rev, actor), daemon=True).start()


def _run_versioned(target, project_id: str, args: tuple, base_rev: int, actor: dict | None = None) -> None:
    from collab.context import BASE_REV, ACTOR

    attribution = ACTOR.set(actor)
    token = BASE_REV.set((project_id, base_rev))
    try:
        target(project_id, *args)
    finally:
        BASE_REV.reset(token)
        ACTOR.reset(attribution)


def start_parse(project_id: str, do_crossref: bool = True, ai: dict | None = None, final: bool = False, extraction_binding: dict | None = None, specification_binding: dict | None = None, sheets: list[str] | None = None) -> dict:
    cur = status(project_id)
    if cur and cur["state"] == "running":
        return cur
    import document_reading
    selection = document_reading.capture(project_id, sheets) if sheets is not None else None
    import suite_extraction
    general = selection is not None and selection["profile"] == "general"
    binding = None if general else (extraction_binding if extraction_binding is not None else suite_extraction.capture(project_id))
    suite_extraction.validate(project_id, binding)
    from specifications import extraction as spec_extraction
    spec_binding=specification_binding if specification_binding is not None else spec_extraction.capture(project_id)
    spec_extraction.validate(project_id,spec_binding)
    with _parse_ticket(project_id, sheets=sheets) as ticket:
        _check_cost_caps(project_id)
        if selection is not None:
            document_reading.charge(project_id, selection)
        store.update_project(project_id, document_reading_mode="extract")
        _set_status(project_id, {"state": "running", "message": "Reading documents with OpenTakeoff…", "started": _now(), "finished": None})
        extra=[binding, spec_binding, selection] if selection else ([binding,spec_binding] if spec_binding else ([binding] if binding else []))
        _launch_parse(_run, project_id, ticket, do_crossref, ai, final, *extra)
        return status(project_id)


def start_reassess(project_id: str) -> dict:
    cur = status(project_id)
    if cur and cur["state"] == "running":
        return cur
    _check_cost_caps(project_id)
    _set_status(project_id, {"state": "running", "message": "Re-assessing substrate & compliance…", "started": _now(), "finished": None})
    _launch(_run_reassess, project_id)
    return status(project_id)


def _run_reassess(project_id: str) -> None:
    from specifications.extraction import session
    try:
        with session(project_id):return _run_reassess_bound(project_id)
    except Exception as e:
        _set_status(project_id, {"state": "error", "message": _customer_error(project_id, e),
                                "started": status(project_id).get("started"), "finished": _now()})


def _run_reassess_bound(project_id: str) -> None:
    from modules.estimator_guide import pipeline
    from modules.estimator_guide.engines import compliance as compliance_engine

    record = store.get_project(project_id) or {}
    name = record.get("name", "Project")
    started = status(project_id).get("started")
    try:
        model = pipeline.load_model(project_id)
        if model is None:
            raise RuntimeError("no model — generate the guide first")
        compliance_engine.run_compliance(model)
        from modules.estimator_guide.engines import spec_gaps as spec_gaps_engine
        from modules.estimator_guide.engines import verification as verification_engine
        spec_gaps_engine.flag_unspecified_finishes(model)
        # Deterministic and free: the cheap re-assess also heals a stale reconciliation
        # RFI (other-trade tags no longer count as gaps) and states the derived
        # exclusions. The loaded model already carries projected decisions, so the
        # estimator's trade verdicts are in force here.
        verification_engine.reconcile_finish_schedule(model)
        verification_engine.derive_trade_exclusions(model)
        # AI work above runs without the lock. Replay edits made while it ran
        # against the result before publishing it.
        with project_write_lock(project_id):
            pipeline._apply_decisions(model, pipeline.load_decisions(project_id))
            pipeline.save_model(project_id, model, by="system")
        open_q = sum(1 for q in model.questions if q.status == "open")
        msg = f"{open_q} open decision(s)"
        _set_status(project_id, {"state": "done", "message": msg, "started": started, "finished": _now()})
        notify.send("OpenTakeoff — re-assessed", f"{name}: {msg}")
    except Exception as e:  # noqa: BLE001
        msg = _customer_error(project_id, e)
        _set_status(project_id, {"state": "error", "message": msg, "started": started, "finished": _now()})


def _derive_and_project(project_id: str, model, record: dict, decisions: list, ai: dict | None = None) -> None:
    from specifications.extraction import session
    with session(project_id):return _derive_and_project_bound(project_id,model,record,decisions,ai)


def _derive_and_project_bound(project_id: str, model, record: dict, decisions: list, ai: dict | None = None) -> None:
    """Shared tail for a full parse and an incremental ingest: run the engines over the
    freshly-(re)assembled model, then project the durable decisions on top (replays
    every estimator edit and runs the authoritative final takeoff), and persist.

    ``ai`` carries the project's per-feature toggles (parser/rfi/risk); a feature that's
    off skips its token-spending engine. Defaults to all-on (the incremental-ingest path)."""
    from modules.estimator_guide import pipeline
    from modules.estimator_guide.engines import compliance as compliance_engine
    from modules.estimator_guide.engines import rfq as rfq_engine
    from modules.estimator_guide.engines import spec_gaps as spec_gaps_engine
    from modules.estimator_guide.engines import takeoff as takeoff_engine
    from modules.estimator_guide.engines import verification as verification_engine

    import background_jobs
    background_jobs.validate_sources(project_id)
    ai = ai or {}
    # Trade-scope verdicts land BEFORE the engines: reconciliation and the derived
    # exclusion lines both ask "is this row ours?", and the estimator's answer is the
    # authoritative one. Idempotent — the full _apply_decisions below replays them.
    pipeline._apply_decisions(
        model, [d for d in decisions if d.get("target") == "schedule_row_scope"])
    # No substrate / moisture risk step (owner 2026-10-27: "drop this completely ... we never do this"): the engine is
    # not run on a read or a reassess, and the read never shows a moisture step.
    compliance_engine.run_compliance(model)
    if ai.get("rfi", True):
        spec_gaps_engine.flag_unspecified_finishes(model)   # before takeoff so gaps → allowance, not a line
    # Maintenance material the spec makes the bidder furnish. Read once, here, off the
    # documents themselves — a furnish-extra clause is easy to read past and it is
    # real product that has to be bought, so the parse surfaces it instead of waiting
    # for someone to remember. Estimator-editable; never let a bad PDF kill the parse.
    try:
        from modules.estimator_guide import attic_stock as attic_engine
        if not model.attic_stock:
            model.attic_stock = attic_engine.detect(project_id)
    except Exception:  # noqa: BLE001
        pass
    rfq_engine.build_rfq(model)
    takeoff_engine.join_takeoff_quantities(model, record.get("takeoff"))
    # Verify plausibility AFTER takeoff (measures populated) and BEFORE decisions
    # project, so a prior "scope confirmed" resolution can bind. Never let a
    # verification hiccup kill the parse.
    try:
        verification_engine.run_verification(model, record.get("market", ""))
        verification_engine.reconcile_finish_schedule(model)   # scheduled tag w/ no scope → gate RFI
        verification_engine.derive_trade_exclusions(model)     # other-trade rows → stated bid exclusions
    except Exception:  # noqa: BLE001
        pass
    from specifications import extraction as spec_extraction
    with project_write_lock(project_id), spec_extraction.publication(project_id):
        background_jobs.validate_sources(project_id)
        spec_extraction.validate(project_id)
        spec_extraction.annotate_model(model)
        import suite_extraction
        suite_extraction.preserve_other_packages(project_id, model)
        spec_extraction.preserve_reviewed_scope(project_id,model)
        pipeline._apply_decisions(model, pipeline.load_decisions(project_id))
        pipeline.save_model(project_id, model, by="system")
        store.update_project(project_id, status="in_review")


def _run(project_id: str, do_crossref: bool, ai: dict | None = None, final: bool = False, extraction_binding: dict | None = None, specification_binding: dict | None = None, selection: dict | None = None) -> None:
    import suite_extraction
    try:
        from specifications.extraction import bound
        import document_reading
        with document_reading.bound(project_id, selection), bound(project_id,specification_binding):
            document_reading.require_queued_selection(selection)
            if selection and selection["profile"] == "general":
                import general_reader
                model = general_reader.run(project_id, progress=lambda m: _progress(project_id, m))
                picked = set(selection['sheets'])
                returned = len({row.get('sheet_id') for row in model.document_reading
                                if row.get('sheet_id') in picked and row.get('status') == 'read'})
                _set_status(project_id, {"state": "done", "message":
                    f"Returned draft facts for {returned}/{len(picked)} selected pages · All facts await human review",
                    "finished": _now()})
                return
            with suite_extraction.bound(project_id, extraction_binding):
                return _run_bound(project_id, do_crossref, ai, final)
    except Exception as error:
        _set_status(project_id, {"state": "error", "message": _error_message(error), "finished": _now()})


def _run_bound(project_id: str, do_crossref: bool, ai: dict | None = None, final: bool = False) -> None:
    from modules.estimator_guide import pipeline

    record = store.get_project(project_id) or {}
    name = record.get("name", "Project")
    started = status(project_id).get("started")
    try:
        # Load estimator decisions BEFORE regenerating facts, so a reparse can't lose
        # them: run_extraction rebuilds the model from documents, the engines derive
        # risks/compliance/gaps/rfq, then the decisions are projected back on top.
        # Facts regenerate; intent sticks.
        decisions = pipeline.load_decisions(project_id)
        model = pipeline.run_extraction(
            project_id, do_crossref=do_crossref,
            progress=lambda m: _progress(project_id, m),
        )
        _progress(project_id, "Building the scope and decisions…")
        _derive_and_project(project_id, model, record, decisions, ai)
        if final:
            # Closeout-outcome capture: pair the estimator's output + reasoning against the
            # parser's extraction (the moat's training signal). Never fail a parse over it.
            try:
                import learning
                learning.capture_snapshot(project_id, model, kind="final_parse")
            except Exception:  # noqa: BLE001
                pass
        open_q = sum(1 for q in model.questions if q.status == "open")
        msg = f"{len(model.scope_items)} scope · {open_q} open decision(s) · {len(model.compliance)} compliance"
        from specifications.extraction import CURRENT as spec_input
        if spec_input.get():msg+=' · specification review remains partial'
        _set_status(project_id, {"state": "done", "message": msg, "started": started, "finished": _now()})
        notify.send("OpenTakeoff — guide ready", f"{name}: {msg}")
    except Exception as e:  # noqa: BLE001 — surface any failure to the user, never hang
        msg = _customer_error(project_id, e)
        _set_status(project_id, {"state": "error", "message": msg, "started": started, "finished": _now()})
        store.update_project(project_id, status="error")  # don't leave it stuck on "generating"
        notify.send("OpenTakeoff — generation failed", f"{name}: {msg}")


def _run_index(project_id: str) -> None:
    import plan_index
    last_sig = None
    while True:
        record = store.get_project(project_id)
        if record is None or record.get("archived"):
            # An archived project is off the board: its queued index never runs ahead of live uploads (live 2026-10-19,
            # new-workspace: a restart resumed an archived set's index and the person's new upload waited behind it).
            # Opening it again re-schedules the read (GET plan-index on a stale index).
            return
        result = plan_index.build(project_id)
        if not result or result.get('state') == 'error':
            raise RuntimeError('Document indexing could not finish. Review the index status before retrying.')
        record = store.get_project(project_id)
        if record is None or not plan_index.is_stale(store.PROJECTS_DIR / project_id, record):
            return      # the scales came with the Plan Indexer's answer (scale_reads)
        # Still stale because the Plan Indexer refused or failed the set (a 400, a 429, an outage): another pass now
        # would only ask again. Stop; the next upload or status read schedules it, after any Retry-After (flooring trade
        # check 2026-11-21: this loop rebuilt ~4 times a second against a refusing platform, sent ~30 jobs a minute, and
        # held the server's shutdown open).
        import plan_indexer_client
        project_dir = store.PROJECTS_DIR / project_id
        files = [f for f in plan_index.plan_files(project_dir, record) if not f.get("superseded_by")]
        served_state = plan_indexer_client.status(project_dir, files).get("state")
        if served_state in ("error", "locked"):
            return
        # Hard loop guard: if a full build() pass made zero progress on the exact same files and state while the
        # indexer is not actively reading (e.g. a mismatched sample index stuck in "ready"), stop instead of spinning
        # forever and starving every queued project behind it.
        sig = (tuple(sorted(f.get("sha256") or "" for f in files)), result.get("state"), result.get("graph_key"), served_state)
        if served_state not in ("pending", "running", "indexing", "queued") and sig == last_sig:
            return
        last_sig = sig




def _run_spec_index(project_id: str, source_sha256: str, request_id: str | None = None) -> None:
    from specifications.service import index
    from specifications import intake
    intake.progress(project_id,source_sha256,state='running',message='Reading specification pages locally')
    result=index(project_id,source_sha256)
    if 'coverage' not in result:
        # locked (no Plan Indexer: the intake already says so) or still being read by it (a later Recheck resumes the job):
        # nothing was published, and neither is a failure of this job
        message=result.get('message') or 'The Plan Indexer is still reading this specification. Recheck the index shortly.'
        _set_status(project_id,{'state':'done','message':message,'finished':_now()})
        return
    partial=bool(result['coverage'].get('unread_or_partial_pages_total'))
    intake.progress(project_id,source_sha256,state='partial' if partial else 'ready',
                    message='Some pages could not be read. Review coverage and retry.' if partial else 'Indexed for cited lookup; review source coverage',coverage=result['coverage'])
    _set_status(project_id,{'state':'done','message':f"Specification evidence indexed; {result['coverage']['pages_read']} pages read. Review coverage before making completeness claims.",
                           'finished':_now()})


def start_ingest(project_id: str, sha: str, specification_binding: dict | None = None, sheets: list[str] | None = None) -> dict:
    """Background-fold one newly-uploaded document into the existing parse (incremental
    intake). Mirrors start_parse; the frontend polls /parse-status the same way."""
    cur = status(project_id)
    if cur and cur["state"] == "running":
        return cur
    import document_reading
    selection = document_reading.capture(project_id, sheets) if sheets is not None else None
    import suite_extraction
    binding = None if selection and selection["profile"] == "general" else suite_extraction.capture(project_id)
    from specifications import extraction as spec_extraction
    spec_binding=specification_binding if specification_binding is not None else spec_extraction.capture(project_id)
    spec_extraction.validate(project_id,spec_binding)
    with _parse_ticket(project_id, sha, sheets=sheets) as ticket:
        _check_cost_caps(project_id)
        if selection is not None:
            document_reading.charge(project_id, selection)
        _set_status(project_id, {"state": "running", "message": "Folding the new document into the estimate…",
                                 "started": _now(), "finished": None})
        extra=[binding, spec_binding, selection] if selection else ([binding,spec_binding] if spec_binding else ([binding] if binding else []))
        _launch_parse(_run_ingest, project_id, ticket, sha, *extra)
        return status(project_id)


def _run_ingest(project_id: str, sha: str, extraction_binding: dict | None = None, specification_binding: dict | None = None, selection: dict | None = None) -> None:
    import suite_extraction
    try:
        from specifications.extraction import bound
        import document_reading
        with document_reading.bound(project_id, selection), bound(project_id,specification_binding):
            document_reading.require_queued_selection(selection)
            if selection and selection["profile"] == "general":
                import general_reader
                general_reader.run(project_id, progress=lambda m: _progress(project_id, m))
                _set_status(project_id, {"state": "done", "message": "Selected pages read; review the source facts", "finished": _now()})
                return
            with suite_extraction.bound(project_id, extraction_binding):
                return _run_ingest_bound(project_id, sha)
    except Exception as error:
        _set_status(project_id, {"state": "error", "message": _error_message(error), "finished": _now()})


def _run_ingest_bound(project_id: str, sha: str) -> None:
    from modules.estimator_guide import pipeline

    record = store.get_project(project_id) or {}
    name = record.get("name", "Project")
    started = status(project_id).get("started")
    try:
        decisions = pipeline.load_decisions(project_id)
        model = pipeline.ingest_document(
            project_id, only_sha=sha,
            progress=lambda m: _progress(project_id, m),
        )
        _progress(project_id, "Re-assessing with the new document…")
        _derive_and_project(project_id, model, record, decisions)
        open_q = sum(1 for q in model.questions if q.status == "open")
        msg = f"{len(model.scope_items)} scope · {open_q} open decision(s)"
        from specifications.extraction import CURRENT as spec_input
        if spec_input.get():msg+=' · specification review remains partial'
        _set_status(project_id, {"state": "done", "message": msg, "started": started, "finished": _now()})
        notify.send("OpenTakeoff — document folded in", f"{name}: {msg}")
    except Exception as e:  # noqa: BLE001
        msg = _customer_error(project_id, e)
        _set_status(project_id, {"state": "error", "message": msg, "started": started, "finished": _now()})
        store.update_project(project_id, status="error")
        notify.send("OpenTakeoff — ingest failed", f"{name}: {msg}")


# ── Site-walk audio: transcribe locally → structure → fold into the estimate ──

def _attach_file(project_id: str, filename: str, text: str, role: str) -> None:
    """Write a generated text artifact into the project's source dir and register it
    as an attachment (kind=attachment, never parsed). Mirrors the /attachments save."""
    from collab.workspace import Lock
    with Lock("file-upload:"+project_id):
        import hashlib

        source_dir = store.PROJECTS_DIR / project_id / "source"
        source_dir.mkdir(parents=True, exist_ok=True)
        safe = filename.replace("/", "_")
        from collab.workspace import write_bytes
        write_bytes(source_dir / safe, text.encode(), replace=True)
        record = store.get_project(project_id) or {}
        saved = [s for s in record.get("source_files", []) if not (isinstance(s, dict) and s.get("name") == safe)]
        saved.append({"name": safe, "bytes": len(text.encode()), "sha256": hashlib.sha256(text.encode()).hexdigest(),
                      "kind": "attachment", "role": role})
        store.update_project(project_id, source_files=saved)

def start_transcribe(project_id: str, audio_name: str) -> dict:
    """Background-transcribe an uploaded audio recording (field recorder file / phone)
    on the host, structure it into Division-9 findings, and fold them into the project
    as durable site_walk_finding decisions + attached transcript. Poll /parse-status."""
    cur = status(project_id)
    if cur and cur["state"] == "running":
        return cur
    _check_cost_caps(project_id)
    _set_status(project_id, {"kind": "transcribe", "state": "running", "message": "Transcribing the recording locally…",
                        "started": _now(), "finished": None})
    _launch(_run_transcribe, project_id, audio_name)
    return status(project_id)


def _loc_title(x: dict) -> str:
    """Prefix a finding's title with its room/area so RFIs and the record read in place."""
    room = (x.get("room") or "").strip()
    area = (x.get("area") or "").strip()
    title = (x.get("title") or "").strip()
    loc = f"Rm {room}" if room else area
    return f"{loc} — {title}" if loc else title


def _run_transcribe(project_id: str, audio_name: str) -> None:
    import transcribe
    from modules.estimator_guide import pipeline
    from modules.estimator_guide.model import rfi_id

    record = store.get_project(project_id) or {}
    name = record.get("name", "Project")
    started = status(project_id).get("started")
    base = audio_name.rsplit(".", 1)[0]
    try:
        audio_path = store.PROJECTS_DIR / project_id / "source" / audio_name
        text = transcribe.transcribe(audio_path)
        _attach_file(project_id, f"Transcript_{base}.md",
                     f"# Site-walk transcript — {audio_name}\n\n{text}\n", role="site-walk")

        _progress(project_id, "Structuring the walk into findings…")
        structured = transcribe.structure_walk(text, project_name=name)
        findings = structured.get("findings", [])

        # Route findings by kind + prep responsibility:
        #   • rfi / prep(others_prep_structure_then_sfg) → durable site_walk_finding
        #     decisions (materialize as RFIs, survive reparse, dedup by title)
        #   • exclusion / prep(by_others_prep) → additive exclusion_add decisions
        #     (land in model.exclusions as real bid exclusions)
        #   • note / prep(sfg_prep|unknown) → findings doc + site_walk record only
        # Room/area/product/prep are folded into the title/rationale and stashed on the
        # decision fields so they survive a reparse and can later bind to a scope item.
        _PRIO_MAP = {"blocking": "blocking", "high": "high", "medium": "high",
                     "low": "nice_to_have", "nice_to_have": "nice_to_have"}
        rfis: list[dict] = []
        excls: list[dict] = []
        notes: list[dict] = []
        records: list[dict] = []   # appended + projected together below (one revision)
        for x in findings:
            title = (x.get("title") or "").strip()
            if not title:
                continue
            kind = x.get("kind", "note")
            prep = x.get("prep_responsibility", "unknown")
            room = (x.get("room") or "").strip()
            area = (x.get("area") or "").strip()
            product = (x.get("product") or "").strip()
            titled = _loc_title(x)
            rbits = [x.get("rationale", "")]
            if product:
                rbits.append(f"Product: {product}.")
            if kind == "prep" and prep != "unknown":
                rbits.append(f"Floor prep: {prep.replace('_', ' ')}.")
            rationale = " ".join(b for b in rbits if b).strip()

            is_exclusion = kind == "exclusion" or (kind == "prep" and prep == "by_others_prep")
            is_handoff = kind == "prep" and prep == "others_prep_structure_then_sfg"

            if is_exclusion:
                excl = titled if titled.lower().startswith(("exclusion", "by-others", "by others")) else f"By-others: {titled}"
                records.append({
                    "ts": _now(), "target": "exclusion_add", "id": rfi_id(excl),
                    "fields": {"text": excl, "source": "site-walk",
                               "room": room, "area": area, "product": product},
                })
                excls.append(x)
            elif kind == "rfi" or is_handoff:
                fields = {"title": titled, "rationale": rationale,
                          "priority": _PRIO_MAP.get(x.get("priority", "high"), "high"),
                          "source": "site-walk", "suggested_recipient": "gc",
                          "room": room, "area": area, "product": product,
                          "prep_responsibility": prep}
                if is_handoff:
                    fields["alternative"] = ("Carry a floor-prep allowance if the "
                        "structural-prep handoff (by others) isn't confirmed before bid.")
                records.append({
                    "ts": _now(), "target": "site_walk_finding", "id": rfi_id(titled),
                    "fields": fields,
                })
                rfis.append(x)
            else:
                notes.append(x)

        # Human-readable findings doc, grouped by room/area, for the estimator to review.
        by_room: dict[str, list[dict]] = {}
        order: list[str] = []
        for x in findings:
            room = (x.get("room") or "").strip()
            area = (x.get("area") or "").strip()
            key = f"Room {room}" if room else (area or "Unassigned")
            if key not in by_room:
                by_room[key] = []
                order.append(key)
            by_room[key].append(x)
        lines = [f"# Site-walk findings — {audio_name}\n"]
        if structured.get("summary"):
            lines += [f"**Summary:** {structured['summary']}\n"]
        lines.append(f"_{len(rfis)} RFIs · {len(excls)} exclusions · {len(notes)} notes_\n")
        for key in order:
            lines.append(f"\n## {key}\n")
            lines.append("| Kind | Prep | Priority | Product | Finding |")
            lines.append("| --- | --- | --- | --- | --- |")
            for x in by_room[key]:
                prep = x.get("prep_responsibility", "") or ""
                prep = "" if prep == "unknown" else prep.replace("_", " ")
                finding = f"{x.get('title','')} — {x.get('rationale','')}".replace("|", "\\|")
                lines.append(f"| {x.get('kind','note')} | {prep} | {x.get('priority','')} "
                             f"| {x.get('product','')} | {finding} |")
        _attach_file(project_id, f"Walk-Findings_{base}.md", "\n".join(lines) + "\n", role="site-walk")

        # Project-level site_walk record (at-a-glance; notes live here, not as RFIs).
        store.update_project(project_id, site_walk={
            "source": audio_name, "summary": structured.get("summary", ""),
            "open_rfis": [_loc_title(x) for x in rfis],
            "exclusions": [_loc_title(x) for x in excls],
            "notes": [_loc_title(x) for x in notes],
            "transcript": f"Transcript_{base}.md", "findings_doc": f"Walk-Findings_{base}.md",
        })

        # Append the findings and re-project in ONE locked step, so they materialize as RFIs
        # immediately when a model exists (otherwise on the first parse) AND each decision's
        # revision stamp is the revision that save produces. Appended earlier and saved here
        # as two steps, another save in between took the stamped number, and the findings
        # read as part of a revision that never contained them.
        if records:
            model = pipeline.record_and_project(project_id, records,
                                                actor=actor_fields({"name": "system", "role": "system"}))
        else:
            model = pipeline.load_model(project_id)
        materialized = sum(1 for r in model.rfis if r.source == "site-walk") if model is not None else 0

        msg = (f"{len(rfis)} RFIs · {len(excls)} exclusions · {len(notes)} notes from the walk"
               + (f" · {materialized} live in the estimate" if model is not None
                  else " · will apply on next parse"))
        _set_status(project_id, {"kind": "transcribe", "state": "done", "message": msg, "started": started, "finished": _now()})
        notify.send("OpenTakeoff — site walk processed", f"{name}: {msg}")
    except Exception as e:  # noqa: BLE001
        msg = _customer_error(project_id, e)
        _set_status(project_id, {"kind": "transcribe", "state": "error", "message": msg, "started": started, "finished": _now()})
        notify.send("OpenTakeoff — transcription failed", f"{name}: {msg}")
