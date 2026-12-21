"""Project routes for the Fire Suppression & Sprinkler model (Beta) + toggleable NFPA 13 coverage add-on.

Mirrors ``hvac_model_api.py``: ``status`` reports model state and cached coverage polygons, ``start`` submits the
current sheet to the hosted model, ``propose`` lands detected sprinkler heads and drawn piping as Suggested shapes
under ``fire_protection`` conditions, and ``POST /coverage`` computes/refreshes NFPA 13 sprinkler head coverage
when the user turns on the coverage add-on or switches hazard class.
"""
from fastapi import APIRouter, Depends, HTTPException, Query, Request
from pydantic import BaseModel, ConfigDict

import sprinkler_model as hosted
import store
from deps import current_user, is_read_only
from project_access import can_access

router = APIRouter(prefix="/api/projects/{project_id}/sprinkler-model", tags=["sprinkler-model"])

DISABLED = "Add the Fire Suppression model (Beta) in the Marketplace to run it on this sheet."


def authorized(project_id, user=Depends(current_user)):
    if not store.is_safe_id(project_id) or not can_access(project_id, user, "read"):
        raise HTTPException(403, "project access required")
    return user


def annotations(pid):
    from main import _ANN_LOCK, _read_annotations, project_write_lock
    with project_write_lock(pid), _ANN_LOCK:
        return _read_annotations(pid)


def _owner(request, user):
    from agent_runtime import receipts
    if request is None:
        return None
    try:
        return receipts.owner(request, user)
    except Exception:  # noqa: BLE001
        return None


def _scale_set(project_id: str, sheet_id: str) -> bool:
    try:
        import floor_auto
        return not floor_auto.scale_missing(project_id, sheet_id)
    except Exception:  # noqa: BLE001
        return True


def _scale_offered(project_id: str, sheet_id: str) -> bool:
    try:
        import scale_labels
        from main import _plan_scale_offer
        offer = _plan_scale_offer(project_id, sheet_id)
        if not offer:
            return False
        return bool(scale_labels.label_upp(offer.get("label") or "")) or bool(
            offer.get("measured_scale") and offer.get("verified") and offer.get("upp")
        )
    except Exception:  # noqa: BLE001
        return False


class SheetRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")
    sheet_id: str
    include_coverage: bool = True
    hazard_class: str | None = None


class CoverageRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")
    sheet_id: str
    hazard_class: str = "ordinary_hazard"
    heads_norm: list[list[float]] | None = None
    page_wh_pt: list[float] | None = None
    pt_per_ft: float | None = None


def _summary(result: dict) -> dict:
    summ = result.get("summary") or {}
    pipe = result.get("pipe_network") or {}
    spec = result.get("specialties_and_schedule") or {}
    cov = result.get("coverage_qa")
    fittings = (pipe.get("fittings") or {}).get("counts") or {}
    raw_heads = result.get("sprinklers") or []
    item_heads = [i for i in (result.get("items") or []) if isinstance(i, dict) and i.get("kind") != "linear" and not i.get("line")]
    head_count = int(summ.get("head_count") or summ.get("sprinkler_heads") or len(raw_heads) or len(item_heads))
    pipe_lf = pipe.get("total_lf") if pipe.get("total_lf") is not None else summ.get("pipe_lf")
    model_ver = result.get("model_version") or result.get("schema")
    return {
        "head_count": head_count,
        "new_head_count": int(summ.get("new_head_count") or 0),
        "demo_head_count": int(summ.get("demo_head_count") or 0),
        "by_subtype": summ.get("by_subtype") or {},
        "pipe_lf": pipe_lf,
        "piping_drawn": bool(pipe.get("piping_drawn") or (pipe_lf or 0) > 0),
        "fitting_count": sum(int(v or 0) for v in fittings.values()),
        "schedule_reconciliation": spec.get("schedule_reconciliation"),
        "coverage_enabled": bool(cov is not None),
        "coverage_qa": cov,
        "page_pt": result.get("page_pt"),
        "pt_per_ft": result.get("pt_per_ft"),
        **({"model_version": model_ver} if model_ver else {}),
    }


def _sheet_has_sprinkler_shapes(ann: dict, sheet_id: str) -> bool:
    """True when at least one Fire Suppression model shape is still present on this sheet."""
    from canvas_export import _parse_key
    want = _parse_key(sheet_id or "")
    for s in ann.get("shapes") or []:
        if not isinstance(s, dict) or _parse_key(s.get("sheet_id") or "") != want:
            continue
        origin = s.get("origin") or {}
        if origin.get("sprinkler") or (origin.get("sweep") or {}).get("method") == "sprinkler_model":
            return True
    return False


def _clear_deleted_sprinkler_receipts(ann: dict, sheet_id: str) -> None:
    """When all sprinkler shapes on a sheet were deleted, prune dead candop_ receipts so re-adding works."""
    from agent_runtime import receipts
    if _sheet_has_sprinkler_shapes(ann, sheet_id):
        return
    live_ids = {s.get("id") for s in ann.get("shapes") or [] if isinstance(s, dict)}
    store_r = ann.get(receipts.KEY)
    if isinstance(store_r, dict):
        for rk in list(store_r):
            rv = store_r.get(rk)
            if not isinstance(rv, dict):
                continue
            r_shapes = {sid for sid in ((rv.get("result") or {}).get("shape_ids") or []) if sid}
            if r_shapes and not (r_shapes & live_ids):
                store_r.pop(rk, None)


@router.get("")
def status(project_id: str, request: Request = None, sheet_id: str = Query(...), user=Depends(authorized)):
    import time
    if not hosted.configured():
        return {"state": "disabled", "sheet_id": sheet_id, "beta": True, "message": DISABLED}
    ann_now = annotations(project_id)
    jid, rec = hosted.latest(ann_now, sheet_id, _owner(request, user))
    if not jid:
        scale_set = _scale_set(project_id, sheet_id)
        return {
            "state": "not_started",
            "sheet_id": sheet_id,
            "beta": True,
            "scale_set": scale_set,
            "scale_offer": not scale_set and _scale_offered(project_id, sheet_id),
        }
    pdir = store.PROJECTS_DIR / project_id
    started = float((rec or {}).get("created") or time.time())
    got = hosted.cached(pdir, jid)
    if got is not None:
        sheet_ref = (rec or {}).get("sheet_id") or sheet_id
        return {
            "state": "done",
            "job_id": jid,
            "sheet_id": sheet_id,
            "beta": True,
            "progress_pct": 100,
            "stage_label": "Complete",
            "added": bool((rec or {}).get("added")) and _sheet_has_sprinkler_shapes(ann_now, sheet_ref),
            **_summary(got),
        }
    try:
        st = hosted.status(jid)
    except hosted.SprinklerModelError as error:
        if error.status == 404:
            scale_set = _scale_set(project_id, sheet_id)
            return {
                "state": "not_started",
                "sheet_id": sheet_id,
                "beta": True,
                "scale_set": scale_set,
                "scale_offer": not scale_set and _scale_offered(project_id, sheet_id),
            }
        raise HTTPException(error.status if 400 <= error.status < 600 else 502, str(error)) from error
    raw = str(st.get("status") or "running")
    out = {
        "state": "done" if raw == "done" else ("failed" if raw == "failed" else "running"),
        "job_id": jid,
        "sheet_id": sheet_id,
        "beta": True,
        "elapsed_seconds": max(0, int(time.time() - started)),
    }
    for k in ("stage", "stage_label", "progress_pct"):
        if st.get(k) is not None:
            out[k] = st[k]
    if out["state"] == "done":
        from main import _ANN_LOCK, _read_annotations, _write_annotations, project_write_lock
        with project_write_lock(project_id), _ANN_LOCK:
            ann = _read_annotations(project_id)
            if hosted.charged(ann, jid, st, project_id):
                _write_annotations(project_id, ann, server_state=True)
        out.update(_summary(hosted.keep(pdir, jid, st)), progress_pct=100, stage_label="Complete")
    elif out["state"] == "failed":
        out["message"] = str(st.get("error") or "The Fire Suppression model could not read this sheet")
    return out


@router.post("/start")
async def start(project_id: str, body: SheetRequest, request: Request, user=Depends(authorized)):
    from pathlib import Path
    from starlette.concurrency import run_in_threadpool
    from agent_runtime import candidates, receipts
    from canvas_export import _parse_key
    from main import _ANN_LOCK, _read_annotations, _write_annotations, ensure_verified_scale, project_write_lock

    if is_read_only(user) or not can_access(project_id, user, "edit"):
        raise HTTPException(403, "project editing permission required to run the Fire Suppression model")
    if not hosted.configured():
        return {"state": "disabled", "sheet_id": body.sheet_id, "beta": True, "message": DISABLED}

    def _capture():
        with project_write_lock(project_id), _ANN_LOCK:
            return candidates.capture(project_id, _read_annotations(project_id), [body.sheet_id], limit=1)

    before = await run_in_threadpool(_capture)
    if before and not next(iter(before.values()))["upp"] and await run_in_threadpool(ensure_verified_scale, project_id, body.sheet_id):
        before = await run_in_threadpool(_capture)
    if not before:
        raise HTTPException(422, "Open this source sheet on the canvas first.")
    dep = next(iter(before.values()))
    if not dep["upp"]:
        raise HTTPException(422, "Set the sheet scale first; the Fire Suppression model measures spacing in feet.")
    name, page = _parse_key(dep["sheet_id"])
    source = store.PROJECTS_DIR / project_id / "source" / Path(name).name
    ft_per_in = 144.0 * float(dep["upp"])
    try:
        started = await run_in_threadpool(
            lambda: hosted.start(
                source,
                page,
                ft_per_in,
                project_id=project_id,
                include_coverage=body.include_coverage,
                hazard_class=body.hazard_class,
            )
        )
    except hosted.SprinklerModelError as error:
        raise HTTPException(error.status if 400 <= error.status < 600 else 502, str(error)) from error
    except (FileNotFoundError, IndexError) as error:
        raise HTTPException(404, "Source sheet not found.") from error

    jid = started.get("job_id") or started.get("id")
    owner_id = _owner(request, user) or receipts.owner(request, user)

    def _remember():
        with project_write_lock(project_id), _ANN_LOCK:
            ann = _read_annotations(project_id)
            hosted.remember(ann, jid, dep["sheet_id"], owner_id, before)
            _write_annotations(project_id, ann, server_state=True)

    await run_in_threadpool(_remember)
    done = str(started.get("status") or "running") == "done"
    return {
        "state": "done" if done else "running",
        "job_id": jid,
        "sheet_id": dep["sheet_id"],
        "beta": True,
        "stage_label": "Complete" if done else "Starting the model",
        "progress_pct": 100 if done else 5,
        "elapsed_seconds": 0,
    }


@router.post("/coverage")
async def coverage_addon(project_id: str, body: CoverageRequest, request: Request, user=Depends(authorized)):
    """Compute/recompute NFPA 13 sprinkler head coverage add-on for the sheet (uses Modal /coverage or local fallback)."""
    from starlette.concurrency import run_in_threadpool

    pdir = store.PROJECTS_DIR / project_id
    jid, _rec = hosted.latest(annotations(project_id), body.sheet_id, _owner(request, user))
    cached_res = hosted.cached(pdir, jid) if jid else None

    heads_norm = body.heads_norm
    if heads_norm is None and cached_res is not None:
        heads_norm = [h["center_norm"] for h in (cached_res.get("sprinklers") or []) if h.get("center_norm") and h.get("scope", "new") != "demo"]
    heads_norm = heads_norm or []

    page_wh = tuple(body.page_wh_pt) if (body.page_wh_pt and len(body.page_wh_pt) >= 2) else tuple((cached_res or {}).get("page_pt") or (2592.0, 1728.0))
    ppf = float(body.pt_per_ft or (cached_res or {}).get("pt_per_ft") or 9.0)
    hz = hosted.normalize_hazard_class(body.hazard_class)

    if hosted.configured() and heads_norm:
        try:
            qa = await run_in_threadpool(lambda: hosted.remote_coverage(heads_norm, page_wh, ppf, hz))
            if qa:
                return {"ok": True, "source": "hosted", "coverage_qa": qa}
        except hosted.SprinklerModelError:
            pass

    qa = hosted.compute_local_coverage(heads_norm, page_wh, ppf, hz)
    return {"ok": True, "source": "local", "coverage_qa": qa}


def _origin_extra(row: dict) -> dict:
    return {
        "sprinkler": {
            "confidence": round(float(row.get("confidence") or 0), 3),
            "review": bool(row.get("review")),
            "scope": row.get("scope", "new"),
            **({"length_model_ft": row["length_model_ft"]} if "length_model_ft" in row else {}),
        }
    }


@router.post("/propose")
async def propose(project_id: str, body: SheetRequest, request: Request, user=Depends(authorized)):
    from types import SimpleNamespace
    from starlette.concurrency import run_in_threadpool
    from starlette.datastructures import Headers
    import agent_tokens
    import config as _cfg
    import main
    from agent_runtime import candidates, receipts
    from deps import AGENT_TOKEN_HEADER

    if is_read_only(user) or not can_access(project_id, user, "edit"):
        raise HTTPException(403, "project editing permission required to add Fire Suppression items")
    if not hosted.configured():
        raise HTTPException(404, DISABLED)

    jid, rec = hosted.latest(annotations(project_id), body.sheet_id, _owner(request, user))
    if not jid or not rec:
        raise HTTPException(404, "Run the Fire Suppression model on this sheet first.")
    pdir = store.PROJECTS_DIR / project_id
    got = hosted.cached(pdir, jid)
    if got is None:
        st = await run_in_threadpool(lambda: hosted.status(jid))
        if st.get("status") != "done":
            raise HTTPException(409, "The Fire Suppression model is still running on this sheet.")
        got = hosted.keep(pdir, jid, st)

    built = hosted.rows(got)
    if not built["markers"] and not built["runs"]:
        return {
            "ok": True,
            "status": "none_proposed",
            "sheet_id": body.sheet_id,
            "proposed_count": 0,
            "by_condition": {},
            "message": "No sprinkler heads or piping were found on this sheet.",
        }

    who = (user or {}).get("name") or ""
    uid = (user or {}).get("user_id") or None
    if not uid and who not in _cfg.ROSTER:
        who = next(iter(_cfg.ROSTER), "Michael")
    tok = agent_tokens.mint_turn(who, sheets=[body.sheet_id], user_id=uid)
    hdrs = dict(request.headers)
    hdrs[AGENT_TOKEN_HEADER.lower()] = tok
    scoped = SimpleNamespace(
        headers=Headers(hdrs),
        state=getattr(request, "state", SimpleNamespace()),
        cookies={},
        url=getattr(request, "url", None),
        client=getattr(request, "client", None),
    )
    try:
        u = main._require_agent(scoped)
        owner = receipts.owner(scoped, u)
        output = {"sheet": rec["sheet_id"], "engine": "sprinkler", "runs": built["runs"], "markers": built["markers"]}

        def publish():
            with main.project_write_lock(project_id), main._ANN_LOCK:
                ann = main._read_annotations(project_id)
                _clear_deleted_sprinkler_receipts(ann, rec["sheet_id"])
                if not _sheet_has_sprinkler_shapes(ann, rec["sheet_id"]):
                    job_rec = (ann.get(hosted.JOBS_KEY) or {}).get(jid)
                    if isinstance(job_rec, dict):
                        job_rec.pop("added", None)
                compact = candidates.register(project_id, ann, output, "sprinkler_model", owner, rec["before"], main._candidate_metrics)
                main._write_annotations(project_id, ann, server_state=True)
            return compact

        compact = await run_in_threadpool(publish)
        placed = [r for r in (compact.get("runs") or []) + (compact.get("markers") or []) if r.get("candidate_id") and not r.get("withheld_reason")]
        by_cond_key: dict = {}
        for r in placed:
            by_cond_key.setdefault((r["condition_name"], r["measure_kind"]), []).append(r)
        proposed, failed, by_condition = 0, [], {}
        for (name, measure), group in by_cond_key.items():
            try:
                made = await run_in_threadpool(
                    main._add_condition_for,
                    project_id,
                    main.AddConditionBody(tag=name, trade="fire_protection", measure_kind=measure),
                    u,
                )
            except HTTPException as error:
                failed.append({"condition": name, "why": str(error.detail)[:160]})
                continue
            cid = made["condition_id"]
            cond_pkg = next((c.get("work_package_id") for c in annotations(project_id).get("conditions") or [] if c.get("id") == cid), None)
            n_ok = 0
            for at in range(0, len(group), main._MAX_AGENT_SHAPES):
                batch = group[at : at + main._MAX_AGENT_SHAPES]
                kept = await _propose_batch(project_id, batch, cid, cond_pkg, scoped, u, owner)
                n_ok += len(kept)
            proposed += n_ok
            if n_ok:
                by_condition[name] = n_ok
    finally:
        agent_tokens.revoke_turn(tok)

    if proposed:
        import time

        def mark_added():
            with main.project_write_lock(project_id), main._ANN_LOCK:
                ann = main._read_annotations(project_id)
                job_rec = (ann.get(hosted.JOBS_KEY) or {}).get(jid)
                if isinstance(job_rec, dict):
                    job_rec["added"] = {"at": time.time(), "count": proposed}
                    main._write_annotations(project_id, ann, server_state=True)

        await run_in_threadpool(mark_added)

    return {
        "ok": proposed > 0 or not failed,
        "status": "done" if proposed else "none_proposed",
        "sheet_id": body.sheet_id,
        "proposed_count": proposed,
        "by_condition": by_condition,
        "failed": failed,
        "message": f"Added {proposed} suggested fire protection items to the sheet." if proposed else "Nothing new was added; these are already on the sheet.",
    }


async def _propose_batch(project_id, batch, condition_id, package, request, u, owner) -> set:
    import main
    from agent_runtime import candidates, receipts

    async def one(rows):
        ids = sorted(r["candidate_id"] for r in rows)
        by_id = {r["candidate_id"]: r for r in rows}
        payload = {"candidate_ids": ids, "condition_id": condition_id}
        return await main._append_agent_shapes(
            project_id,
            [],
            request,
            u,
            operation_payload=payload,
            operation_id_override="candop_" + receipts.digest(payload)[:48],
            origin_extra=[_origin_extra(by_id[i]) for i in ids],
            prepare=lambda ann: candidates.resolve(
                project_id,
                ann,
                ids,
                condition_id,
                owner,
                main._candidate_metrics,
                suite_packages=frozenset({package} if package else ()),
            ),
        )

    try:
        return set((await one(batch)).get("candidate_ids") or [])
    except HTTPException:
        pass
    kept = set()
    for r in batch:
        try:
            kept |= set((await one([r])).get("candidate_ids") or [])
        except HTTPException:
            continue
    return kept
