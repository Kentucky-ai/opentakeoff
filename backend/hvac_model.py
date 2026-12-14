"""Client for Kentucky AI's hosted HVAC model (Beta) — a paid feature of the signed-in account, wired like the floor model (floor_model.py).

The service finds the ductwork on a mechanical plan sheet by system (supply, return, exhaust, outside air), flex duct and piping with
their lengths, and counts grilles / registers / diffusers, equipment, fittings and dampers / valves / risers. This module sends ONE page
(extracted from the project's source PDF, never the whole set), keeps the job id in the project's annotations (``_hvac_model_jobs``) with
the dependency snapshot taken at start, keeps a finished job's answer beside the project (``index/hvac_model/<job>.json``, so opening the
panel again costs nothing), and turns it into candidate rows for ``agent_runtime.candidates.register`` (kind ``hvac_model``: linear runs
and one-point counts) that hvac_model_api proposes as Suggested shapes.

Every call goes through Kentucky AI's model routes (``{platform}/api/ka/v1/models/<hvac slug>/jobs`` to submit a sheet, ``/jobs/<id>`` for
its status and, once done, its items; platform contract, kentucky/hvac_jobs.py) with the signed-in account's token. This app holds no HVAC
key: the service's own key lives on the platform (KA_EXTERNAL_AUTH "hvac"). The model is found as the My models row whose id contains
"hvac", the way the floor model is found by "floor". Without it on the account nothing is offered and nothing is traced.

Item geometry: the platform answers pixels of the page as drawn plus ``frame`` {width_px, height_px}; dividing by them gives the fractions
of the page (``verts_norm``) every shape here uses — the same frame as the floor model's ``visual_norm``.
"""
from __future__ import annotations

import json
import logging
import re
import time
from pathlib import Path

import httpx

import floor_model

JOBS_KEY = "_hvac_model_jobs"
JOB_TTL_S = 7 * 24 * 3600
TIMEOUT_S = 30.0
MAX_JOBS = 200
# Bump when the way a finished job becomes candidates changes: a result kept by older code is read again from the service.
PUBLISH_VERSION = 2
LOW_CONFIDENCE = 0.8     # below this an item is shown as "check" (the model's own review flag counts too)

NOT_ON_ACCOUNT = ("the HVAC model is not on this company's Kentucky AI account (add it from the Marketplace)")


try:
    from kentucky_ai import PaidFeatureLocked as _Locked
except Exception:  # noqa: BLE001 - the module is always there in the app; tests may stub it
    class _Locked(Exception):
        pass


class HvacModelError(Exception):
    def __init__(self, status: int, message: str):
        super().__init__(message)
        self.status = status


def mode() -> str:
    """'gateway' (Kentucky AI hosted models on the signed-in account) or 'off'."""
    try:
        import kentucky_ai
        return "gateway" if kentucky_ai.has("hosted_models") else "off"
    except Exception:   # noqa: BLE001 - an unreadable account reads as off
        return "off"


def configured() -> bool:
    return mode() != "off" and not not_on_account()


ABSENT_RECHECK_S = 600.0
_ABSENT: dict = {"until": 0.0}
AVAILABLE_UP_S, AVAILABLE_DOWN_S, AVAILABLE_PROBE_S = 300.0, 120.0, 4.0
_AVAILABLE: dict = {"ok": None, "until": 0.0}


def not_on_account() -> bool:
    return time.monotonic() < _ABSENT["until"]


def note_absent(status: int = 404) -> None:
    """Kentucky AI answered 404 on the model's own route: it is not on this account (asked again after ABSENT_RECHECK_S)."""
    _ABSENT["until"] = time.monotonic() + ABSENT_RECHECK_S
    _AVAILABLE.update(ok=False, until=_ABSENT["until"])
    logging.getLogger("spline").debug("the HVAC model is not on this Kentucky AI account (HTTP %s on %s)", status, HVAC_SLUG())


def forget_state() -> None:
    _ABSENT["until"] = 0.0
    _AVAILABLE.update(ok=None, until=0.0)


def available(transport=None) -> bool:
    """configured() and the model answered its health check recently. Never raises."""
    if not configured():
        return False
    now = time.monotonic()
    if _AVAILABLE["ok"] is not None and now < _AVAILABLE["until"]:
        return bool(_AVAILABLE["ok"])
    ok = False
    try:
        r = _send(transport, "GET", "", timeout=AVAILABLE_PROBE_S)
        if r.status_code == 404:
            note_absent(404)
            return False
        js = r.json() if r.status_code == 200 else {}
        ok = bool(js.get("ok")) and js.get("configured", True) is not False
    except (httpx.HTTPError, ValueError, HvacModelError, _Locked):
        ok = False
    _AVAILABLE.update(ok=ok, until=now + (AVAILABLE_UP_S if ok else AVAILABLE_DOWN_S))
    return ok


def mark_down() -> None:
    _AVAILABLE.update(ok=False, until=time.monotonic() + AVAILABLE_DOWN_S)


def HVAC_SLUG() -> str:   # noqa: N802 - read per call: the company's model list can change
    import claude
    return claude.model_slug("hvac", "kai-hvac-detector")


def _client(transport: httpx.BaseTransport | None = None) -> httpx.Client:
    if mode() == "off":
        raise HvacModelError(503, "the HVAC model is not set up on this workspace")
    import ai_context
    import claude
    headers = {"Authorization": "Bearer " + claude.hosted_token(), **ai_context.headers()}
    return httpx.Client(base_url=f"{claude.hosted_url()}/{HVAC_SLUG()}", timeout=TIMEOUT_S, transport=transport, headers=headers)


def _send(transport, method: str, path: str, **kw) -> httpx.Response:
    """One request to the model's route. An access token refused as expired is refreshed once and the request sent again."""
    with _client(transport) as c:
        r = c.request(method, path, **kw)
    if r.status_code in (401, 403):
        import ka_account
        if ka_account.expired_token(r.status_code, r) and ka_account.refreshed_token():
            with _client(transport) as c:
                r = c.request(method, path, **kw)
    return r


def _raise(r: httpx.Response) -> None:
    if r.status_code < 400:
        return
    if r.status_code in (401, 402, 403):
        # a paid or permission refusal (no card, credits used up, the spending limit, the model not on the account, signed out):
        # the app's paid-feature lock (402 paid_feature_locked: "Add the model" / "Add a card"), in the platform's words, never
        # the platform's raw status passed through as an error (analytics 2026-12: HVAC runs ended in raw 402/403)
        raise _locked(r)
    try:
        err = r.json().get("error") or {}
    except ValueError:
        err = {}
    msg = err.get("message") or f"the HVAC model service returned {r.status_code}"
    if r.status_code == 429:
        msg = f"{msg}; try again in {err.get('retry_after_s') or r.headers.get('Retry-After') or 'a while'} s"
    raise HvacModelError(502 if r.status_code >= 500 else r.status_code, msg)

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


def start(source_pdf: Path, page: int, ft_per_in: float | None = None, transport=None, project_id: str | None = None,
          *, use_tta: bool = False) -> dict:
    """-> the job ({id, status, deduplicated, ...}). Sends the sheet's scale as ``ft_per_in`` when set (omits it when
    None so the model's scale auto-detect runs) and ``use_tta=false`` by default for fast turnaround."""
    data = floor_model.page_pdf(source_pdf, page)     # the one page, byte-identical every time, rotation kept
    t0 = time.monotonic()
    params = {"page": "0", "use_tta": "true" if use_tta else "false"}
    if ft_per_in is not None and float(ft_per_in) > 0:
        params["ft_per_in"] = f"{float(ft_per_in):.6f}"
    r = _send(transport, "POST", "/jobs", content=data, params=params, headers={"Content-Type": "application/pdf"})
    if r.status_code == 404:
        note_absent(404)
        raise HvacModelError(404, NOT_ON_ACCOUNT)
    _raise(r)
    out = r.json()
    if out.get("deduplicated") is False and "charged_usd" in out:
        _log(out["charged_usd"], int((time.monotonic() - t0) * 1000), project_id, out.get("model_version") or out.get("model"))
    return out


def status(job_id: str, transport=None) -> dict:
    r = _send(transport, "GET", f"/jobs/{job_id}")
    _raise(r)
    return r.json()


ARTIFACT_MEDIA = {
    "pdf": ("application/pdf", "overlay_by_size.pdf"),
    "csv": ("text/csv; charset=utf-8", "bidsheet.csv"),
}


def artifact(job_id: str, kind: str, transport=None) -> tuple[bytes, str, str]:
    """Download an optional job output (``pdf`` -> overlay_by_size.pdf, ``csv`` -> bidsheet.csv) via the platform."""
    if kind not in ARTIFACT_MEDIA:
        raise HvacModelError(400, f"unsupported HVAC artifact kind: {kind}")
    r = _send(transport, "GET", f"/jobs/{job_id}/{kind}", timeout=60.0)
    if r.status_code == 404:
        raise HvacModelError(404, f"the {kind.upper()} output is not available for this HVAC job")
    _raise(r)
    media, fname = ARTIFACT_MEDIA[kind]
    return r.content, r.headers.get("content-type") or media, fname


MODEL_LOG_NAME = "hvac-v3"


def _log(usd: float, latency_ms: int, project_id: str | None, model_version: str | None = None) -> None:
    """The per-sheet charge into the workspace AI log, so /api/ai-spend shows HVAC-model credits beside token spend."""
    import ai_context
    import ai_log
    ai_log.log_call(model=str(model_version or MODEL_LOG_NAME)[:80], kind="hvac_model", project_id=project_id,
                    user=ai_context.USER.get() or None, latency_ms=latency_ms, usd=float(usd or 0.0))


def charged(ann: dict, job_id: str, st: dict, project_id: str | None) -> bool:
    """Log a finished job's charge once (status can be polled many times). The caller holds the annotations lock and writes ``ann`` back."""
    rec = (ann.get(JOBS_KEY) or {}).get(job_id)
    if rec is None or "charged_usd" not in st or rec.get("charged_usd") is not None:
        return False
    rec["charged_usd"] = float(st["charged_usd"] or 0.0)
    _log(rec["charged_usd"], int(max(0.0, time.time() - float(rec.get("created") or time.time())) * 1000), project_id,
         st.get("model_version") or st.get("model"))
    return True


def health(transport=None) -> dict:
    """What a health report says: the mode, and (when on) whether the model answers. Never raises."""
    m = mode()
    out = {"mode": m, "status": "off" if m == "off" else "unreachable"}
    if m == "off":
        out["reason"] = "the HVAC model needs Kentucky AI hosted models on the signed-in account"
        return out
    if not_on_account():
        return {**out, "status": "off", "reason": NOT_ON_ACCOUNT}
    try:
        r = _send(transport, "GET", "", timeout=5.0)
        if r.status_code == 404:
            note_absent(404)
            return {**out, "status": "off", "reason": NOT_ON_ACCOUNT}
        js = r.json() if r.status_code == 200 else {}
    except (httpx.HTTPError, ValueError, HvacModelError, _Locked):
        js = {}
    if js.get("ok") and js.get("configured", True) is not False:
        out.update(status="on", model=js.get("model"))
    elif js and not js.get("configured", True):
        out.update(status="off", reason="the platform has no key for the HVAC model yet")
    else:
        out["reason"] = "the HVAC model did not answer its health check"
    return out


# ── the jobs this project started ─────────────────────────────────────────────────────────────

def remember(ann: dict, job_id: str, sheet_id: str, owner: str, before: dict) -> None:
    jobs = ann.setdefault(JOBS_KEY, {})
    now = time.time()
    for k in [k for k, v in jobs.items() if now - v.get("created", 0) > JOB_TTL_S]:
        del jobs[k]
    while len(jobs) >= MAX_JOBS:
        del jobs[min(jobs, key=lambda k: jobs[k].get("created", 0))]
    jobs[job_id] = {"sheet_id": sheet_id, "owner": owner, "created": now, "before": before}


def latest(ann: dict, sheet_id: str, owner=None) -> tuple[str | None, dict | None]:
    """The newest job for a sheet: the caller's own when there is one, else a teammate's (whose result is the same page)."""
    jobs = [(rec.get("created", 0), jid, rec) for jid, rec in (ann.get(JOBS_KEY) or {}).items() if rec.get("sheet_id") == sheet_id]
    mine = [j for j in jobs if owner is None or j[2].get("owner") == owner]
    pick = max(mine, key=lambda j: j[0]) if mine else None
    return (pick[1], pick[2]) if pick else (None, None)


# ── results kept beside the project ───────────────────────────────────────────────────────────

def cache_path(project_dir: Path, job_id: str) -> Path:
    return Path(project_dir) / "index" / "hvac_model" / (re.sub(r"[^A-Za-z0-9_-]", "_", job_id)[:64] + ".json")


def cached(project_dir: Path, job_id: str) -> dict | None:
    try:
        got = json.loads(cache_path(project_dir, job_id).read_text())
    except (OSError, ValueError):
        return None
    return got if isinstance(got, dict) and got.get("publish_version") == PUBLISH_VERSION else None


def keep(project_dir: Path, job_id: str, st: dict) -> dict:
    """The finished job's answer (items, audit, frame, model_version) as kept: nothing the platform did not send, plus the version."""
    keys = ("schema", "model_version", "scale_ft_per_in", "is_vector_pdf", "audit", "items", "frame",
            "render_width_px", "render_height_px", "px_per_ft", "n_review")
    got = {k: st[k] for k in keys if k in st}
    if "model_version" not in got and st.get("model"):
        got["model_version"] = str(st["model"])
    got["publish_version"] = PUBLISH_VERSION
    path = cache_path(project_dir, job_id)
    try:
        path.parent.mkdir(parents=True, exist_ok=True)
        tmp = path.with_suffix(".tmp")
        tmp.write_text(json.dumps(got))
        tmp.replace(path)
    except OSError:
        logging.getLogger("spline").warning("could not keep the HVAC model's answer for %s", job_id, exc_info=True)
    return got


# ── an answer as takeoff rows ─────────────────────────────────────────────────────────────────
# label (the platform's item label) -> (condition base name, how it is measured)
CONDITIONS = {
    "supply_duct": ("Supply duct", "linear"),
    "return_duct": ("Return duct", "linear"),
    "exhaust_duct": ("Exhaust duct", "linear"),
    "outside_air_duct": ("Outside air duct", "linear"),
    "duct": ("Duct, air type not clear", "linear"),
    "flex_duct": ("Flex duct", "linear"),
    "pipe": ("Piping", "linear"),
    "grille": ("Grilles, registers & diffusers", "count"),
    "equipment": ("Equipment (air handlers, fans, units)", "count"),
    "fitting": ("Duct fittings", "count"),
    "accessory": ("Dampers, valves & risers", "count"),
}
# Rigid duct & piping runs carry one condition per System x Size (e.g. "Supply duct 12x10"); unlabeled runs land under
# "<System> — Needs size" and are explicitly flagged for verification (never hidden, never guessed).
SIZED_KINDS = frozenset({"supply_duct", "return_duct", "exhaust_duct", "outside_air_duct", "duct", "pipe"})
NOT_PLACED: dict[str, str] = {}
_UNLABELED = re.compile(r"^\s*(?:unlabeled(?:\s*\(verify\))?|unknown|none|n/?a|-+|—)\s*$", re.I)


def clean_size(raw) -> str | None:
    """Normalized duct/pipe size label (e.g. '12x10', '8\"Ø'), or None when blank / UNLABELED (VERIFY)."""
    s = " ".join(str(raw or "").split())
    if not s or _UNLABELED.match(s):
        return None
    # compact rect dimensions like 12"x10" or 12" x 10" -> 12x10 while preserving round diameter marks (8"Ø)
    m = re.fullmatch(r'(\d+(?:\.\d+)?)\s*"?\s*[xX×]\s*(\d+(?:\.\d+)?)\s*"?', s)
    if m:
        return f"{m.group(1)}x{m.group(2)}"
    return s


def condition_name(kind: str, size: str | None) -> str:
    """Condition name for one HVAC item: System x Size for sized duct/pipe/flex, '<System> — Needs size' when unlabeled."""
    base, _measure = CONDITIONS[kind]
    if kind in SIZED_KINDS:
        return f"{base} {size}" if size else f"{base} — Needs size"
    if kind == "flex_duct" and size:
        return f"{base} {size}"
    return base


def _frame(result: dict) -> tuple[float, float]:
    """Rendered pixel dimensions: prefers ``frame.{width_px, height_px}`` or schema v3.1 top-level ``render_*_px``."""
    frame = result.get("frame") or {}
    w = float(frame.get("width_px") or result.get("render_width_px") or 0)
    h = float(frame.get("height_px") or result.get("render_height_px") or 0)
    return w, h


def review_text(reason: str, confidence: float) -> str:
    """The model's review reason in plain words (it sends codes like ``unlabeled_size_verify``, ``ambiguous_sys=RA(0.51)``)."""
    r = str(reason or "")
    if r.startswith("unlabeled_size"):
        return "No size printed on the drawing: check it"
    if r.startswith("ambiguous_sys"):
        return "Not sure which system this belongs to: check it"
    if r.startswith("low_fg_conf"):
        return "Not sure this is really here: check it"
    return "Low confidence: check it" if confidence < LOW_CONFIDENCE else "Check it"


def _clamp(v: float) -> float:
    return min(1.0, max(0.0, v))


def _norm(pt, w: float, h: float) -> list:
    return [round(_clamp(float(pt[0]) / w), 6), round(_clamp(float(pt[1]) / h), 6)]


def _label(item: dict, size: str | None = None) -> str:
    a = item.get("attrs") or {}
    kind = item.get("label")
    if kind in SIZED_KINDS:
        return size or "Needs size"
    if kind == "flex_duct":
        return size or "Flex"
    if kind == "grille":
        parts = [str(a["attached_tag"]) if a.get("attached_tag") else "", f"{a['attached_cfm']:g} CFM" if isinstance(a.get("attached_cfm"), (int, float)) else ""]
        return " · ".join(p for p in parts if p) or "Grille"
    if kind == "equipment":
        return str(a.get("attached_tag") or "Equipment")
    if kind == "fitting":
        return str(a.get("attached_tag") or size or "Fitting")
    if kind == "accessory":
        return str(a.get("attached_tag") or size or "Damper / valve / riser")
    return str(kind or "")


def rows(result: dict) -> dict:
    """A kept answer -> {'runs': [...], 'markers': [...], 'skipped': {...}}: rows for candidates.register. Every row carries ``condition``
    (CONDITIONS key), ``condition_name`` (System x Size for duct/pipe, '<System> — Needs size' when unlabeled), ``measure_kind``,
    ``label``, ``confidence``, ``review`` / ``review_note`` and, for a run, ``length_model_ft`` (+ ``sheet_metal_sf`` when present)."""
    w, h = _frame(result)
    if w <= 0 or h <= 0:
        raise HvacModelError(422, "the HVAC model did not say how big the page is; run it again")
    runs, markers, skipped = [], [], {}
    for it in result.get("items") or []:
        kind = it.get("label")
        if kind not in CONDITIONS:
            if kind in NOT_PLACED:
                skipped[kind] = skipped.get(kind, 0) + 1
            continue
        a = it.get("attrs") or {}
        conf = float(it.get("confidence") if it.get("confidence") is not None else 1.0)
        size = clean_size(a.get("attached_size"))
        missing_size = kind in SIZED_KINDS and size is None
        reason = a.get("review_reason") or ("unlabeled_size_verify" if missing_size else "")
        review = bool(a.get("review")) or conf < LOW_CONFIDENCE or missing_size
        label = _label(it, size) + (" (check)" if review else "")
        cond_name = condition_name(kind, size)
        measure_kind = CONDITIONS[kind][1]
        sm_sf = it.get("sheet_metal_sf") if it.get("sheet_metal_sf") is not None else a.get("sheet_metal_sf")
        row = {"condition": kind, "condition_name": cond_name, "measure_kind": measure_kind,
               "label": label, "confidence": conf, "review": review,
               **({"review_note": review_text(reason, conf)} if review else {}),
               **({"size": size} if size else {}),
               **({"sheet_metal_sf": float(sm_sf)} if isinstance(sm_sf, (int, float)) else {}),
               **({"tag": a["attached_tag"]} if a.get("attached_tag") else {}),
               **({"cfm": a["attached_cfm"]} if isinstance(a.get("attached_cfm"), (int, float)) else {})}
        if measure_kind == "linear":
            line = it.get("line")
            if not (isinstance(line, list) and len(line) >= 2):
                continue
            pts = [_norm(p, w, h) for p in line]
            if all(p == pts[0] for p in pts):
                continue
            row["points_norm"] = pts
            if it.get("length_ft") is not None:
                row["length_model_ft"] = it["length_ft"]
            runs.append(row)
        else:
            b = it.get("box")
            if isinstance(b, list) and len(b) >= 4:
                row["center_norm"] = _norm([(b[0] + b[2]) / 2, (b[1] + b[3]) / 2], w, h)
            elif isinstance(it.get("line"), list) and it["line"]:
                mid = it["line"][len(it["line"]) // 2]
                row["center_norm"] = _norm(mid, w, h)
            else:
                continue
            markers.append(row)
    return {"runs": runs, "markers": markers, "skipped": skipped}
