"""Client for the hosted floor model (it33b) — a Kentucky AI hosted model (a paid feature of the signed-in account).

The service finds every floor room on a plan sheet and returns room polygons. This module sends ONE page
(extracted from the project's source PDF, never the whole set), keeps the job id in the project's annotations
(``_floor_model_jobs``) with the dependency snapshot taken at start, and turns a finished job into candidate rows
for ``agent_runtime.candidates.register`` (kind ``floor_model``) so the chat proposes them by candidate ID like
every other analysis.

Every call goes through Kentucky AI's model routes (``{platform}/api/ka/v1/models/<floor slug>/jobs`` to submit a sheet,
``/jobs/<id>`` for its status, ``/predict`` for a click; platform contract) with the signed-in account's token; the service holds the model and scopes jobs to the account. This app holds no
floor-model key. Without hosted models on the account the floor takeoff traces rooms from the wall lines (free, local)
and says the floor model needs Kentucky AI models.
"""
from __future__ import annotations

import base64
import hashlib
import logging
import os
import threading
import time
import uuid
from pathlib import Path

import httpx

JOBS_KEY = "_floor_model_jobs"
JOB_TTL_S = 7 * 24 * 3600
TIMEOUT_S = 30.0
MAX_JOBS = 200
# Bump when the way a finished job becomes candidates changes (rows, _repaired, the candidate contract): a job published
# by older code is then published afresh instead of returning its old answer (live 2026-10-17, Set G A130: the
# re-run after the #443 repair returned run 1's answer, the 11,941 SF open gym still withheld).
# 3: notches/holes on no wall filled (floor_notches, live 2026-10-18 Office AE-102)
# 4: edges put on the drawn linework, straight (floor_edges, live 2026-10-18 Office AE-102 storefronts)
# 5: no hatch-snag zigzags, no mid-run vertices, self-crossing corners repaired (floor_edges #527)
# 6: a straightened room is stored only in a form the candidate contract accepts (touching holes folded in)
# 7: wall bodies and anything past the exterior walls taken out of the outlines (floor_outside, live 2026-10-19 Office A801)
# 8: a room whose island hole crosses itself or its outline is repaired, not withheld (live 2026-10-19 Restaurant A120)
# 9: openings run straight, no bevels; a room stops at its transition line (floor_openings / floor_transitions,
#    live 2026-10-19 Bank A-121)
# 10: separate verified thin connections on paired plans and recheck schedule names
PUBLISH_VERSION = 10


NOT_ON_ACCOUNT = ("the floor model is not on this company's Kentucky AI account (add it from the Marketplace); rooms are "
                  "traced from the wall lines")


try:
    from kentucky_ai import PaidFeatureLocked as _Locked
except Exception:  # noqa: BLE001 - the module is always there in the app; tests may stub it
    class _Locked(Exception):
        pass


class FloorModelError(Exception):
    def __init__(self, status: int, message: str, code: str = ""):
        super().__init__(message)
        self.status = status
        self.code = code


# The model's service dropped the connection, timed out or answered 502/503/504 (live e2e: a connection reset came back
# as a bare 500 "internal error"). A sheet is charged when its job ends, so a start that never got through is not.
UNREACHABLE = ("The Floors & Rooms model could not be reached just now. Nothing was charged — try again in a moment.")
UNREACHABLE_CODE = "model_unreachable"


def unreachable() -> FloorModelError:
    return FloorModelError(503, UNREACHABLE, UNREACHABLE_CODE)


def _direct_override() -> tuple[str, str]:
    """Optional dev override (OTP_FLOOR_MODEL_URL + OTP_FLOOR_MODEL_API_KEY) to test a live Modal floor model directly."""
    url = os.getenv("OTP_FLOOR_MODEL_URL", "").strip().rstrip("/")
    key = os.getenv("OTP_FLOOR_MODEL_API_KEY", "").strip()
    return url, key


def mode() -> str:
    """'direct' (dev Modal override), 'gateway' (Kentucky AI hosted models on the signed-in account), or 'off'."""
    url, _ = _direct_override()
    if url:
        return "direct"
    try:
        import kentucky_ai
        return "gateway" if kentucky_ai.has("hosted_models") else "off"
    except Exception:   # noqa: BLE001 - an unreadable account reads as off
        return "off"


def configured() -> bool:
    return mode() != "off" and not not_on_account()


# The company's account has no floor model (Kentucky AI answers 404 on its route: it was never added from the
# Marketplace, or was removed). Not an outage: every floor-model feature shows its "add from Marketplace" state, the
# takeoff runs its usual fallback, nothing is retried in a loop, and it is said once at debug. Asked again after
# ABSENT_RECHECK_S, so a model added from the Marketplace is picked up without a restart.
ABSENT_RECHECK_S = 600.0
_ABSENT: dict = {"until": 0.0, "logged": False}


def not_on_account() -> bool:
    return time.monotonic() < _ABSENT["until"]


def note_absent(status: int = 404) -> None:
    """Kentucky AI answered 404 on the floor model's own route: the model is not on this account."""
    _ABSENT["until"] = time.monotonic() + ABSENT_RECHECK_S
    _AVAILABLE.update(ok=False, until=_ABSENT["until"])
    if not _ABSENT["logged"]:
        _ABSENT["logged"] = True
        logging.getLogger("spline").debug("the floor model is not on this Kentucky AI account (HTTP %s on %s): "
                                          "floor-model features show 'add from Marketplace'", status, FLOOR_SLUG())


# Whether the floor model ANSWERS, not only whether a path to it is set up (2026-11-08: the model's host was taken out
# for a few days while the gateway stayed configured; every floor takeoff then spent 10 s on a 502, offered "re-run with
# the floor model", and the assistant got the model-on method). Cached: a probe at most every AVAILABLE_UP_S while it
# answers and AVAILABLE_DOWN_S while it does not; a failed start marks it down at once (mark_down).
AVAILABLE_UP_S, AVAILABLE_DOWN_S, AVAILABLE_PROBE_S = 300.0, 120.0, 4.0
_AVAILABLE: dict = {"ok": None, "until": 0.0}


_FLOOR_CAT_SLUG: str | None = None


def _catalogue_floor_slug() -> str | None:
    """Resolve the company's added floor model slug from GET /v1/tools when /v1/models does not list it."""
    global _FLOOR_CAT_SLUG
    try:
        import kentucky_ai
        import plan_models
        if not kentucky_ai.signed_in_now():
            return None
        row = plan_models._catalogue_row(kentucky_ai, "floors")
        if row:
            m = row.get("model") if isinstance(row.get("model"), dict) else {}
            s_ = str(m.get("slug") or row.get("slug") or "").strip()
            if s_:
                _FLOOR_CAT_SLUG = s_
                return s_
    except Exception:  # noqa: BLE001
        pass
    return None


def available(transport=None) -> bool:
    """configured() and the model answered its health check recently. Never raises."""
    if not configured():
        return False
    if os.getenv("OTP_FLOOR_MODEL_ASSUME_UP", "") == "1":
        return True
    now = time.monotonic()
    if _AVAILABLE["ok"] is not None and now < _AVAILABLE["until"]:
        return bool(_AVAILABLE["ok"])
    ok = False
    try:
        r = _send(transport, "GET", "", timeout=30.0 if mode() == "direct" else AVAILABLE_PROBE_S)
        if r.status_code == 404:
            if transport is None and mode() == "gateway" and _catalogue_floor_slug():
                ok = True
            else:
                note_absent(404)
                return False
        elif r.status_code == 405 and transport is None and mode() == "gateway" and _catalogue_floor_slug():
            ok = True
        else:
            js = r.json() if r.status_code == 200 else {}
            ok = bool(js.get("ok")) and js.get("configured", True) is not False
    except (httpx.HTTPError, ValueError, FloorModelError, _Locked):
        ok = False
    _AVAILABLE.update(ok=ok, until=now + (AVAILABLE_UP_S if ok else AVAILABLE_DOWN_S))
    return ok


def mark_down() -> None:
    """A start that failed (502, no answer): the model counts as unavailable until the next probe window."""
    _AVAILABLE.update(ok=False, until=time.monotonic() + AVAILABLE_DOWN_S)


def _client(transport: httpx.BaseTransport | None = None) -> httpx.Client:
    m = mode()
    if m == "off":
        raise FloorModelError(503, "the floor model is not set up on this workspace")
    if m == "direct":
        url, key = _direct_override()
        headers = {"x-api-key": key} if key else {}
        return httpx.Client(base_url=url, timeout=60.0, transport=transport, headers=headers)
    import claude
    import ai_context
    headers = {"Authorization": "Bearer " + claude.hosted_token(), **ai_context.headers()}
    return httpx.Client(base_url=f"{claude.hosted_url()}/{FLOOR_SLUG()}", timeout=TIMEOUT_S, transport=transport,
                        headers=headers)


def _send(transport, method: str, path: str, **kw) -> httpx.Response:
    """One request to the floor model's route. An access token refused as expired (401, or 403 "unauthorized") is
    refreshed once and the request sent again (_client reads the token on each call); any other answer is returned."""
    def once():
        try:
            with _client(transport) as c:
                return c.request(method, path, **kw)
        except httpx.TransportError:   # connection refused / reset, DNS, a timeout: the service is unreachable
            raise unreachable() from None
    r = once()
    if mode() == "gateway" and r.status_code in (401, 403):
        import ka_account
        if ka_account.expired_token(r.status_code, r) and ka_account.refreshed_token():
            r = once()
    return r


def FLOOR_SLUG() -> str:   # noqa: N802 - read per call: the company's model list can change
    import claude
    s = claude.model_slug("floor", "")
    if s:
        return s
    return _FLOOR_CAT_SLUG or "floor-rooms"


def _raise(r: httpx.Response) -> None:
    if r.status_code < 400:
        return
    if r.status_code in (401, 402, 403) and mode() != "direct":
        # a paid or permission refusal (no card, credits used up, the spending limit, the model not on the account, signed out):
        # the app's paid-feature lock (402 paid_feature_locked: "Add the model" / "Add a card"), in the platform's words, never
        # the platform's raw status passed through as an error (analytics 2026-12: HVAC runs ended in raw 402/403)
        raise _locked(r)
    try:
        err = r.json().get("error") or {}
    except ValueError:
        err = {}
    if not isinstance(err, dict):
        err = {}
    if mode() != "direct" and str(err.get("code") or "") in _paid_codes():
        # the same refusal for money in another status (a 409 / 429 / 400 card or limit refusal): still the lock, never an
        # error the Floors card showed under "Ready to find rooms on this sheet" (as hvac_model, 2026-12-15)
        raise _locked(r)
    msg = err.get("message") or f"floor model service returned {r.status_code}"
    if r.status_code == 429:
        msg = f"{msg}; try again in {err.get('retry_after_s') or r.headers.get('Retry-After') or 'a while'} s"
    if r.status_code in (502, 503, 504):
        raise unreachable()
    raise FloorModelError(502 if r.status_code >= 500 else r.status_code, msg)

def _paid_codes() -> frozenset:
    try:
        from kentucky_ai import PAID_REFUSAL_CODES
        return PAID_REFUSAL_CODES
    except ImportError:     # tests may stub kentucky_ai
        return frozenset()


def _locked(r: httpx.Response):
    """The kentucky_ai.PaidFeatureLocked a 401/402/403 from the model's route stands for (hosted_models)."""
    import kentucky_ai
    try:
        kentucky_ai.forget()     # the card or the account may have changed: ask again next time
    except Exception:  # noqa: BLE001
        pass
    if r.status_code == 401:
        return kentucky_ai.PaidFeatureLocked("hosted_models", signed_in=False)
    return kentucky_ai.refusal_from("hosted_models", r)


def page_pdf(source_pdf: Path, page: int) -> bytes:
    """The one page as its own PDF (rotation and crop box kept, so the service's visual frame is the canvas frame)."""
    import io
    from pypdf import PdfReader, PdfWriter
    src = PdfReader(source_pdf)
    if not 0 <= page < len(src.pages):
        raise IndexError(f"page {page + 1} of {len(src.pages)}")
    out = PdfWriter()
    out.add_page(src.pages[page])
    try:
        out.compress_identical_objects(remove_identicals=True, remove_orphans=True)
    except Exception:  # noqa: BLE001 - deduping decodes every stream; one pypdf cannot decode stays as it is
        # live 2026-10-19, Restaurant Chili Georgetown A110: a JBIG2 image ("jbig2dec binary is not available") made every
        # floor takeoff on the sheet a 500. The page goes as copied, a little larger, still byte-identical per call.
        logging.getLogger("spline").info("page %s of %s sent without object dedupe", page + 1, source_pdf.name, exc_info=True)
        out = PdfWriter()
        out.add_page(src.pages[page])
    # byte-identical every time (pypdf writes no /ID or timestamps): the service dedupes a repeat of the same page + scale
    # to the finished job instead of running the model again
    buf = io.BytesIO()
    out.write(buf)
    return buf.getvalue()


_SYNC_JOBS: dict[str, dict] = {}
_SYNC_LOCK = threading.Lock()
_SYNC_MAX = 64


def _floor_predict_fallback(data: bytes, ppf: float | None, transport=None, project_id: str | None = None) -> dict:
    """Call POST /predict with vector PDF (inputs.pdf_b64 + pt_per_ft) when a gateway/endpoint does not expose /jobs
    (e.g. Kentucky AI Marketplace models proxied on /v1/models/<slug>/predict). Caches the completed job so status()
    returns it in the same shape as GET /jobs/<id>."""
    t0 = time.monotonic()
    body = {
        "inputs": {
            "pdf_b64": base64.b64encode(data).decode(),
            "page": 0,
            **({"pt_per_ft": round(float(ppf), 6)} if ppf else {}),
            "frame": "visual_norm",
            "tta": False,
        }
    }
    r = _send(transport, "POST", "/predict", json=body, timeout=290.0)
    if r.status_code == 404:
        note_absent(404)
        raise FloorModelError(404, NOT_ON_ACCOUNT)
    _raise(r)
    js = r.json()
    out = (js.get("outputs") or js) if isinstance(js, dict) else {}
    if not isinstance(out, dict):
        raise FloorModelError(502, "floor model returned an invalid answer")
    gj = out if out.get("type") == "FeatureCollection" else out.get("geojson")
    if not isinstance(gj, dict) or gj.get("type") != "FeatureCollection":
        raise FloorModelError(502, "floor model predict answer carried no GeoJSON FeatureCollection")
    jid = str(out.get("job_id") or f"sh_sync_{uuid.uuid4().hex[:14]}")
    now = time.time()
    rec = {
        "id": jid,
        "status": "done",
        "stage": "done",
        "stage_label": "Complete",
        "progress_pct": 100,
        "created": now,
        "finished": now,
        "rooms": gj,
        "model": (out.get("model") or {}).get("version") if isinstance(out.get("model"), dict) else str(out.get("version") or ""),
        "summary": out.get("summary") or {},
        "deduplicated": bool(out.get("deduplicated", False)),
        **{k: js[k] for k in ("charged_credits", "charged_usd") if k in js},
    }
    with _SYNC_LOCK:
        while len(_SYNC_JOBS) >= _SYNC_MAX:
            _SYNC_JOBS.pop(next(iter(_SYNC_JOBS)), None)
        _SYNC_JOBS[jid] = rec
    if not rec["deduplicated"] and "charged_usd" in rec:
        _log(rec["charged_usd"], int((time.monotonic() - t0) * 1000), project_id)
    return {"id": jid, "status": "done", "position": 0, "deduplicated": rec["deduplicated"],
            **{k: rec[k] for k in ("charged_credits", "charged_usd") if k in rec}}


def start(source_pdf: Path, page: int, ppf: float | None, transport=None, project_id: str | None = None) -> dict:
    """-> the job ({id, status, position, ...}). A new sheet is charged to the account when it ends (status carries
    ``charged_usd`` then); a page already run is free."""
    data = page_pdf(source_pdf, page)
    form = {"page": "0", **({"ppf": f"{ppf:.6f}"} if ppf else {})}
    t0 = time.monotonic()
    # the raw page; the service builds the model's form itself
    r = _send(transport, "POST", "/jobs", content=data, params=form, headers={"Content-Type": "application/pdf"})
    if r.status_code in (400, 405):
        # Kentucky AI Marketplace models routed only on /predict reject raw PDF POST /jobs with 400/405:
        # fall back to POST /predict with JSON inputs.pdf_b64 + pt_per_ft (vector PDF, never PNG).
        return _floor_predict_fallback(data, ppf, transport=transport, project_id=project_id)
    if r.status_code == 404:
        note_absent(404)
        raise FloorModelError(404, NOT_ON_ACCOUNT)
    _raise(r)
    out = r.json()
    if out.get("deduplicated") is False and "charged_usd" in out:   # a service that charges at submission
        _log(out["charged_usd"], int((time.monotonic() - t0) * 1000), project_id)
    return out


def _log(usd: float, latency_ms: int, project_id: str | None) -> None:
    """The per-sheet charge into the workspace AI log, so /api/ai-spend shows floor-model credits beside token spend."""
    import ai_context
    import ai_log
    ai_log.log_call(model=MODEL_LOG_NAME, kind="floor_model", project_id=project_id, user=ai_context.USER.get() or None,
                    latency_ms=latency_ms, usd=float(usd or 0.0))


MODEL_LOG_NAME = "it33b"


def health(transport=None) -> dict:
    """What /api/reading/health reports: the mode, and (when on) the model the service runs. Never raises."""
    m = mode()
    out = {"mode": m, "model": None, "status": "off" if m == "off" else "unreachable"}
    if m == "off":
        out["reason"] = "the floor model needs Kentucky AI hosted models on the signed-in account; rooms are traced from the wall lines"
        return out
    if not_on_account():
        return {**out, "status": "off", "reason": NOT_ON_ACCOUNT}
    try:
        r = _send(transport, "GET", "", timeout=30.0 if m == "direct" else 5.0)
        if r.status_code == 404:
            note_absent(404)
            return {**out, "status": "off", "reason": NOT_ON_ACCOUNT}
        js = r.json() if r.status_code == 200 else {}
    except (httpx.HTTPError, ValueError, FloorModelError, _Locked):
        js = {}
    if m == "gateway" and js and not js.get("configured", True):
        return {**out, "status": "off", "reason": "the control plane has no floor-model key; rooms are traced from the wall lines"}
    if js.get("ok"):
        out.update(status="on", model=js.get("model"),
                   **{k: js[k] for k in ("pricing", "typical_sheet_credits", "sheet_max_credits") if k in js})
    else:
        out["reason"] = "the floor model did not answer its health check; rooms are traced from the wall lines"
    return out


def status(job_id: str, transport=None) -> dict:
    with _SYNC_LOCK:
        hit = _SYNC_JOBS.get(job_id)
    if hit is not None:
        return dict(hit)
    r = _send(transport, "GET", f"/jobs/{job_id}", params={"frame": "visual_norm"})
    _raise(r)
    return r.json()


def click(job_id: str, x: float, y: float, transport=None) -> dict:
    r = _send(transport, "POST", "/predict", json={"job_id": job_id, "x": x, "y": y, "frame": "visual_norm"})
    _raise(r)
    return r.json()


def remember(ann: dict, job_id: str, sheet_id: str, owner: str, before: dict) -> None:
    jobs = ann.setdefault(JOBS_KEY, {})
    now = time.time()
    for k in [k for k, v in jobs.items() if now - v.get("created", 0) > JOB_TTL_S]:
        del jobs[k]
    while len(jobs) >= MAX_JOBS:
        del jobs[min(jobs, key=lambda k: jobs[k].get("created", 0))]
    jobs[job_id] = {"sheet_id": sheet_id, "owner": owner, "created": now, "before": before}


def owns(rec: dict, owner: str | None) -> bool:
    """The job is this person's: they started it, or a later start of theirs on the same sheet and scale took it up
    (adopt), e.g. the canvas card's run and the Add rooms press after it (two identities of one person)."""
    return bool(rec) and owner is not None and (rec.get("owner") == owner or owner in (rec.get("owners") or []))


def job(ann: dict, job_id: str, owner: str) -> dict | None:
    rec = (ann.get(JOBS_KEY) or {}).get(job_id)
    return rec if owns(rec, owner) else None


# What a job's answer depends on: the page sent (the source file, the page) and the scale it was sent with (ppf comes from
# upp), plus the page frame the rooms come back in. Another sheet setting changes only how its rooms are published.
REUSE_KEYS = ("sheet_id", "source_hash", "page", "upp", "dims", "rotation")


def reusable(ann: dict, before: dict, owner: str | None = None) -> str | None:
    """The job already started on this sheet with this page and scale (newest; the caller's own first), or None when
    there is none or the scale, the source or the page changed since. Bug 2026-12-15: the Add rooms press started a NEW
    job for the run the card had just finished, and the platform refused the repeat for payment before the service could
    dedupe it (a free account's last run never landed; a paying one is charged twice). The caller checks the service
    still has it (an expired or lost job is started again)."""
    if not before:
        return None
    sheet, dep = next(iter(before.items()))
    want = tuple(dep.get(k) for k in REUSE_KEYS)
    now = time.time()
    found = []
    for jid, rec in (ann.get(JOBS_KEY) or {}).items():
        if not isinstance(rec, dict) or now - rec.get("created", 0) > JOB_TTL_S:
            continue
        prev = (rec.get("before") or {}).get(rec.get("sheet_id")) or {}
        if rec.get("sheet_id") == sheet and tuple(prev.get(k) for k in REUSE_KEYS) == want:
            found.append((owns(rec, owner), rec.get("created", 0), jid))
    return max(found)[2] if found else None


def adopt(ann: dict, job_id: str, owner: str, before: dict) -> bool:
    """Take up an existing job (reusable) for this start: the caller may read and publish it, and its rooms are published
    under the sheet as it is now (another sheet setting may have changed since; page and scale have not). The charge
    already logged stays logged. -> True when the record changed. The caller holds the annotations lock and writes back."""
    rec = (ann.get(JOBS_KEY) or {}).get(job_id)
    if rec is None:
        return False
    changed = False
    if not owns(rec, owner):
        rec.setdefault("owners", []).append(owner)
        changed = True
    if rec.get("before") != before or (rec.get("published") or {}).get("publish_version", PUBLISH_VERSION) != PUBLISH_VERSION:
        # published under the old snapshot, or by older code: published afresh (under this snapshot)
        rec["before"] = before
        rec.pop("published", None)
        rec.pop("refused", None)
        changed = True
    return changed


def publish_once(ann: dict, job_id: str, out: dict) -> bool:
    """Keep a finished job's published (geometry-free) answer on its record, so later status calls return the same
    candidate IDs. -> True when the record changed. The caller holds the annotations lock and writes ``ann`` back."""
    rec = (ann.get(JOBS_KEY) or {}).get(job_id)
    if rec is None or rec.get("published", {}).get("analysis_id") == out.get("analysis_id"):
        return False
    out["publish_version"] = PUBLISH_VERSION
    rec["published"] = out
    rec.setdefault("finished_at", time.time())     # when its rooms were stored: the card's run time stops here
    return True


def published_live(ann: dict, rec: dict, project_id: str, owner: str, fetch) -> dict | None:
    """The job's earlier published answer while every candidate in it is still current (not expired, same source,
    scale and sheet settings); None sends the caller back to the service to publish afresh. The source/scale check
    runs once (every room of a job shares its sheet); each candidate is checked for existence, owner and expiry."""
    out = rec.get("published") or {}
    ids = [r["candidate_id"] for r in out.get("rooms", []) if r.get("candidate_id")]
    if not out or not ids or out.get("publish_version") != PUBLISH_VERSION:
        return None
    from datetime import datetime, timezone
    try:
        first = fetch(project_id, ann, ids[0], owner)            # expiry + source/scale snapshot, once
        now = datetime.now(timezone.utc).isoformat()
        for cid in ids[1:]:
            record = fetch(project_id, ann, cid, owner, fresh=False)
            if record["expires_at"] <= now or record["dependencies"] != first["dependencies"]:
                return None
    except Exception:  # noqa: BLE001 - any stale or missing candidate means publish again
        return None
    return {**out, "repeat": True,
            "repeat_note": "Same finished result and the same candidate IDs as the earlier status call; nothing was re-run "
                           "or re-registered. Rooms already proposed still show here; check get_annotations for what is pending."}


def box(verts) -> list | None:
    """[x0, y0, x1, y1] of a ring in the visual_norm frame, 4 places."""
    pts = [p for p in (verts or []) if isinstance(p, (list, tuple)) and len(p) == 2]
    if not pts:
        return None
    return [round(min(p[0] for p in pts), 4), round(min(p[1] for p in pts), 4), round(max(p[0] for p in pts), 4), round(max(p[1] for p in pts), 4)]


def rows(feature_collection: dict) -> list[dict]:
    """GeoJSON (visual_norm frame) -> candidate rows. Rooms with holes are kept as rows with ``holes_norm``, which the
    candidate contract withholds (and says why) rather than proposing them without their holes."""
    out = []
    for f in feature_collection.get("features", []):
        rings, repaired = _repaired(f["geometry"]["coordinates"])
        ext = [list(p) for p in rings[0][:-1]] if rings and rings[0][:1] == rings[0][-1:] else [list(p) for p in rings[0]]
        row = {"verts_norm": ext, "room": "", "area_sf_model": f["properties"].get("area_sf"), "index": f["properties"].get("index"),
               "source": f["properties"].get("source", "room"),
               **({"closed_by": f["properties"]["closed_by"]} if f["properties"].get("closed_by") else {})}
        if len(rings) > 1:
            row["holes_norm"] = [[list(p) for p in r] for r in rings[1:]]
        if row["source"] == "face":
            row["note"] = "assembled face the floor model did not keep as a room: check it is floor before proposing"
        elif repaired:
            row["note"] = "outline repaired (the model's outline or an island in it crossed itself; area unchanged): check it"
        out.append(row)
    # Each row is told apart by its index (its room check, its place on the sheet): an answer whose indices repeat (one
    # numbered per copy of a plan drawn twice: 0-7 then 0-4) gave rooms of one copy the other's places, the copies looked
    # 3 + 10 instead of 8 + 5, no copy was offered and all 13 rooms were saved (tester 2026-12-18, A3-101). Repeated or
    # missing indices are numbered afresh, in order.
    seen = [r["index"] for r in out]
    if len(set(seen)) != len(seen) or any(i is None for i in seen):
        for i, r in enumerate(out):
            r["index"] = i
    return out


def _repaired(rings: list) -> tuple[list, bool]:
    """The model sometimes returns a ring that touches or crosses itself at one point (a pinch at a doorway), or a hole
    (a casework island) whose own ring crosses itself or touches the room's outline, which the candidate contract rightly
    refuses. Repair it only when the repair keeps the area (within 1 %) in one piece; else return it as is, so it is
    withheld with its reason. Live 2026-10-19, Restaurant A120 on a fresh trial upload: the kitchen (1,063 SF) and the dining
    room (716 SF), 90 % of the floor, were withheld because each one's island hole crossed itself."""
    try:
        from shapely.geometry import Polygon
        from shapely.ops import unary_union
        from shapely.validation import make_valid
        poly = Polygon(rings[0], rings[1:])
        if poly.is_valid or poly.area <= 0:
            return rings, False

        # make_valid can nest: a GeometryCollection holding a MultiPolygon plus a zero-area LineString (live 2026-10-17,
        # Set G A130: the 11,941 SF open gym was withheld because only top-level Polygons were looked at)
        def polygons(g):
            return [g] if g.geom_type == "Polygon" else [p for part in getattr(g, "geoms", []) for p in polygons(part)]

        def one_piece(g, of):
            parts = polygons(g)
            if not parts:
                return None
            big = max(parts, key=lambda q: q.area)
            return big if big.is_valid and of > 0 and abs(big.area / of - 1) <= 0.01 else None

        outline = Polygon(rings[0])
        outline_parts = polygons(make_valid(outline)) if not outline.is_valid else [outline]
        if not outline_parts:
            return rings, False
        outline_ok = one_piece(unary_union(outline_parts), sum(q.area for q in outline_parts))
        if outline_ok is None:
            return rings, False
        holes = [h for r in rings[1:] for h in polygons(make_valid(Polygon(r)))]
        if any(not outline_ok.buffer(1e-9).intersects(h) for h in holes):
            return rings, False                                 # a hole outside its room: withheld
        hole_area = unary_union(holes).intersection(outline_ok).area if holes else 0.0
        big = one_piece(outline_ok.difference(unary_union(holes)) if holes else outline_ok, outline_ok.area - hole_area)
        if big is None:
            return rings, False
        return [[list(c) for c in big.exterior.coords]] + [[list(c) for c in r.coords] for r in big.interiors], True
    except (ValueError, TypeError, ImportError):
        return rings, False


def charged(ann: dict, job_id: str, st: dict, project_id: str | None) -> bool:
    """Log a finished gateway job's measured charge into the AI log once (status can be polled many times).
    -> True when it logged now. The caller holds the annotations lock and writes ``ann`` back."""
    rec = (ann.get(JOBS_KEY) or {}).get(job_id)
    if rec is None or "charged_usd" not in st or rec.get("charged_usd") is not None:
        return False
    rec["charged_usd"] = float(st["charged_usd"] or 0.0)
    _log(rec["charged_usd"], int(timing(st).get("model_s", 0.0) * 1000), project_id)
    return True


def timing(st: dict) -> dict:
    """The service's own clock for a job: model run, queue wait and wall seconds, whichever its status carries.
    Logged with the charge and kept on the run record, so per-sheet floor-model time is visible without the box
    (2026-10-18: the charge was logged at 0 ms and the app recorded no model time)."""
    out = {}
    created, started, finished = (st.get(k) for k in ("created", "started", "finished"))
    if isinstance(st.get("seconds"), (int, float)):
        out["model_s"] = round(float(st["seconds"]), 1)
    elif started and finished:
        out["model_s"] = round(max(0.0, finished - started), 1)
    if created and started:
        out["queue_s"] = round(max(0.0, started - created), 1)
    if created and finished:
        out["wall_s"] = round(max(0.0, finished - created), 1)
    return out
