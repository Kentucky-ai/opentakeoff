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
from kentucky_ai import PAID_REFUSAL_CODES

JOBS_KEY = "_hvac_model_jobs"
JOB_TTL_S = 7 * 24 * 3600
TIMEOUT_S = 30.0
# Starting a job uploads the sheet and waits while the platform hands it to the model, which can cold-start for about 30 s or more;
# the platform itself waits up to 240 s for that, so the start request gets the same budget.
START_TIMEOUT_S = 250.0
MAX_JOBS = 200
# Bump when the way a finished job becomes candidates changes: a result kept by older code is read again from the service.
PUBLISH_VERSION = 3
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
    if not isinstance(err, dict):
        err = {}
    if str(err.get("code") or "") in PAID_CODES:
        # the same refusal for money in another status (a 409 / 429 card or limit refusal): still the lock, never an error
        # whose words the card showed under "Ready to find ductwork on this sheet" (bug 2026-12-15)
        raise _locked(r)
    msg = err.get("message") or f"the HVAC model service returned {r.status_code}"
    if r.status_code == 429:
        msg = f"{msg}; try again in {err.get('retry_after_s') or r.headers.get('Retry-After') or 'a while'} s"
    raise HvacModelError(502 if r.status_code >= 500 else r.status_code, msg)

PAID_CODES = PAID_REFUSAL_CODES   # kentucky_ai's: money or the card, whatever HTTP status they come with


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
    r = _send(transport, "POST", "/jobs", content=data, params=params, headers={"Content-Type": "application/pdf"},
              timeout=START_TIMEOUT_S)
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
    prior = jobs.get(job_id) or {}
    jobs[job_id] = {"sheet_id": sheet_id, "owner": owner, "created": now, "before": before}
    if prior.get("added") and prior.get("sheet_id") == sheet_id and prior.get("before") == before:
        jobs[job_id]["added"] = prior["added"]          # the same sheet run again (deduplicated to this job): still on the sheet
        if prior.get("held"):
            jobs[job_id]["held"] = prior["held"]        # and the runs it held for the scale's confirmation are still held
    if prior.get("charged_usd") is not None:
        jobs[job_id]["charged_usd"] = prior["charged_usd"]   # its charge was logged once already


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


def _resolved_flex(result: dict) -> list | None:
    """Use the resolved paths as a complete set, or leave the original components intact."""
    from math import dist, isfinite
    paths = result.get("flex_polylines_v8")
    if not isinstance(paths, list) or not paths:
        return None
    audit = result.get("audit") or {}
    try:
        w, h = _frame(result)
        ppf = _px_per_ft(result)
        if not all(isfinite(v) and v > 0 for v in (w, h, ppf)) or len(paths) != audit["flex_polylines_count"]:
            return None
        converted = []
        for path in paths:
            pts = [[float(x) * ppf, float(y) * ppf] for x, y in path["points_ft"]]
            if len(pts) < 2 or any(not (0 <= x <= w and 0 <= y <= h) for x, y in pts):
                return None
            length = sum(dist(a, b) for a, b in zip(pts, pts[1:])) / ppf
            if length <= 0 or not abs(length - float(path["lf"])) <= 0.02:
                return None
            converted.append({"label": "flex_duct", "line": pts, "length_ft": length,
                              "attrs": {"attached_size": path.get("size"), "sys_name": path.get("system"),
                                        "review": True, "review_reason": "verify_flex_path"}})
        total = sum(r["length_ft"] for r in converted)
        if not abs(total - float(audit["total_flex_lf"])) <= 0.06 + 0.005 * len(paths):
            return None
        return converted
    except (TypeError, ValueError, KeyError, OverflowError, IndexError):
        return None


def keep(project_dir: Path, job_id: str, st: dict) -> dict:
    """The finished job's answer (items, audit, frame, model_version) as kept: nothing the platform did not send, plus the version."""
    keys = ("schema", "model_version", "scale_ft_per_in", "is_vector_pdf", "audit", "items", "frame",
            "render_width_px", "render_height_px", "px_per_ft", "n_review")
    got = {k: st[k] for k in keys if k in st}
    if "model_version" not in got and st.get("model"):
        got["model_version"] = str(st["model"])
    if st.get("flex_polylines_v8"):
        curves = _resolved_flex(st)
        if curves:
            got["items"] = [it for it in got.get("items") or [] if it.get("label") != "flex_duct"] + curves
            got["flex_paths"] = len(curves)
        else:
            got["flex_paths_invalid"] = True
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
NOT_PLACED: dict[str, str] = {}      # label -> why that kind is not booked, for a kind the model finds and the takeoff leaves out
NO_LINE = "the model sent no line to draw it"
_UNLABELED = re.compile(r"^\s*(?:unlabeled(?:\s*\(verify\))?|unsized|unknown|none|n/?a|-+|—)\s*$", re.I)


def pipe_dimension(value):
    """Read a positive nominal diameter. A service mark alone is legend evidence."""
    if not value:
        return None, None
    text = str(value).strip().upper().replace("”", '"').replace("″", '"')
    if re.fullmatch(r"[A-Z][A-Z/]{0,11}", text):
        return None, text
    # Fractional, mixed and decimal inches. Keep an optional service suffix.
    match = re.fullmatch(
        r'(?:(\d{1,3}(?:\.\d+)?|\.\d+)|(?:(\d{1,3})[ -])?(\d{1,3})/(\d{1,3}))'
        r'\s*(?:"|IN\b|MM\b)?\s*([A-Z][A-Z/]*)?', text)
    if match:
        positive = float(match[1]) > 0 if match[1] else 0 < int(match[3]) < int(match[4])
        return (value if positive else None), match[5] if positive else None
    metric = re.fullmatch(r"DN\s*([1-9]\d{0,3})(?:\s+([A-Z][A-Z0-9/]*))?", text)
    if metric:
        return value, metric[2]
    return None, None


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


# A grille, register or diffuser by the system the model put it on (its own sys_name): a supply outlet is a diffuser or
# register, the others are grilles. One condition each, so the Library can price each by what it is (retest 2026-12-16:
# every grille, register and diffuser came in as one condition with no size, and the Library offered none of them).
GRILLE_BY_SYSTEM = {"supply": "Supply diffusers & registers", "return": "Return grilles", "exhaust": "Exhaust grilles",
                    "outside_air": "Outside air grilles", "transfer": "Transfer grilles"}
_SYS_PREFIX = (("SA", "supply"), ("SUP", "supply"), ("RA", "return"), ("RET", "return"), ("EA", "exhaust"), ("EX", "exhaust"),
               ("OA", "outside_air"), ("TA", "transfer"), ("TR", "transfer"))


def system_of(attrs: dict | None) -> str:
    """The air system the model put an item on, from its own ``sys_name`` (SA, RA, EA_KEX, OA_MA …); "" when not said."""
    name = str((attrs or {}).get("sys_name") or "").strip().upper()
    return next((sys for prefix, sys in _SYS_PREFIX if name.startswith(prefix)), "")


def condition_name(kind: str, size: str | None, system: str = "") -> str:
    """Condition name for one HVAC item: System x Size for sized duct/pipe/flex, '<System> — Needs size' when unlabeled; a
    grille by its system (GRILLE_BY_SYSTEM); a grille, fitting or damper with its size when the model printed one."""
    base, _measure = CONDITIONS[kind]
    if kind in SIZED_KINDS:
        return f"{base} {size}" if size else f"{base} — Needs size"
    if kind == "grille":
        base = GRILLE_BY_SYSTEM.get(system, base)
        return f"{base} {size}" if size else base
    if kind in ("flex_duct", "fitting", "accessory") and size:
        return f"{base} {size}"
    return base


def _empirical_px_per_ft(result: dict) -> float:
    """Median pixels-per-foot measured directly from rigid duct/pipe lines vs their reported ``length_ft``."""
    from math import hypot
    from statistics import median
    ratios = []
    for it in result.get("items") or ():
        if not isinstance(it, dict) or it.get("label") not in SIZED_KINDS:
            continue
        line = it.get("line")
        lf = it.get("length_ft")
        if not isinstance(line, list) or len(line) < 2 or not isinstance(lf, (int, float)) or lf < 1.0:
            continue
        try:
            px = sum(hypot(float(b[0]) - float(a[0]), float(b[1]) - float(a[1])) for a, b in zip(line, line[1:]))
        except (TypeError, ValueError, IndexError):
            continue
        if px > 5.0:
            ratios.append(px / float(lf))
    return float(median(ratios)) if ratios else 0.0


def _assumed_frame_scale(result: dict) -> float:
    """When the platform guessed ``frame.basis == 'assumed'`` (e.g. hardcoded 5529.6 px long side for 1/8\"=1'-0\")
    for a sheet the HVAC model rendered at a different scale (e.g. 1/4\"=1'-0\" at 2765 px -> 2x shrink), reconcile
    the frame using the rigid duct lines' own exact pixels-per-foot (or 19.2 px/ft default on grille-only sheets)."""
    frame = result.get("frame") or {}
    if frame.get("basis") != "assumed":
        return 1.0
    try:
        ppt = float(frame.get("px_per_pt") or 0)
        scale_fpi = float(result.get("scale_ft_per_in") or 0)
    except (TypeError, ValueError):
        return 1.0
    if ppt <= 0 or scale_fpi <= 0:
        return 1.0
    assumed_ppf = ppt * 72.0 / scale_fpi
    emp_ppf = _empirical_px_per_ft(result)
    if emp_ppf > 0:
        ratio = emp_ppf / assumed_ppf
    elif scale_fpi < 7.5 and assumed_ppf > 21.0:
        # Grille/equipment-only sheet with zero rigid duct runs: model renders at 19.2 px/ft
        ratio = 19.2 / assumed_ppf
    else:
        return 1.0
    if abs(ratio - 1.0) <= 0.05 or not (0.1 <= ratio <= 4.0):
        return 1.0
    # Sanity check: scaled frame must still contain the model's items
    w = float(frame.get("width_px") or result.get("render_width_px") or 0) * ratio
    h = float(frame.get("height_px") or result.get("render_height_px") or 0) * ratio
    if w <= 0 or h <= 0:
        return 1.0
    max_x = max_y = 0.0
    for it in result.get("items") or ():
        if not isinstance(it, dict):
            continue
        b = it.get("box")
        if isinstance(b, list) and len(b) == 4:
            try:
                max_x = max(max_x, float(b[2]))
                max_y = max(max_y, float(b[3]))
            except (TypeError, ValueError):
                pass
    if max_x > w * 1.03 or max_y > h * 1.03:
        return 1.0
    return ratio


def _frame(result: dict) -> tuple[float, float]:
    """Rendered pixel dimensions: prefers ``frame.{width_px, height_px}`` or schema v3.1 top-level ``render_*_px``,
    self-healing ``basis == 'assumed'`` frames whose assumed DPI disagrees with the items' empirical px_per_ft."""
    frame = result.get("frame") or {}
    w = float(frame.get("width_px") or result.get("render_width_px") or 0)
    h = float(frame.get("height_px") or result.get("render_height_px") or 0)
    k = _assumed_frame_scale(result)
    return w * k, h * k


_SUGGESTION_SOURCES = {
    "inline": "an in-line label and measured duct walls",
    "ocr": "nearby drawing text",
    "leader": "a traced leader",
    "branch": "a connected run",
    "repeat": "matching labels elsewhere on this sheet",
}


def duct_suggestion(reason: str) -> str | None:
    """Use only a single, validated review hint. It never becomes a condition size."""
    tokens = [part for part in reason.split(";") if part.startswith("suggest_size=")]
    if len(tokens) != 1:
        return None
    match = re.fullmatch(r'suggest_size=([1-9]\d{0,2}x[1-9]\d{0,2}|[1-9]\d?"Ø)\|([a-z]+)', tokens[0])
    if match and (source := _SUGGESTION_SOURCES.get(match[2])):
        return f"Possible {match[1]} from {source}. Verify before estimating."
    return None


def review_text(reason: str, confidence: float) -> str:
    """The model's review reason in plain words (it sends codes like ``unlabeled_size_verify``, ``ambiguous_sys=RA(0.51)``)."""
    r = str(reason or "")
    if r.startswith("size_conflict="):
        values = r.split(";", 1)[0].split("=", 1)[1].split("|")
        if len(values) == 2:
            return f"Check conflicting duct sizes {values[0][:32]} and {values[1][:32]}"
        return "Check the conflicting duct sizes"
    if r.startswith("invalid_pipe_size"):
        return "Check the pipe diameter. The detected size is invalid"
    if r.startswith("pipe_service_only="):
        return "Check the pipe diameter. Only the service was identified"
    if r.startswith("unlabeled_size"):
        return "No size verified for this run"
    if r.startswith("ambiguous_sys"):
        return "Not sure which system this belongs to: check it"
    if r == "verify_flex_path":
        return "Verify the curved flex path"
    if r.startswith("low_fg_conf"):
        return "Not sure this is really here: check it"
    return "Low confidence: check it" if confidence < LOW_CONFIDENCE else "Check it"


def _clamp(v: float) -> float:
    return min(1.0, max(0.0, v))


def _norm(pt, w: float, h: float) -> list:
    return [round(_clamp(float(pt[0]) / w), 6), round(_clamp(float(pt[1]) / h), 6)]


def _clamp_pt(pt) -> list:
    return [round(_clamp(float(pt[0])), 6), round(_clamp(float(pt[1])), 6)]


def _outline(item: dict, w: float, h: float) -> list | None:
    """The object's drawn outline in page fractions: the model's own ``polygon_norm``, else its pixel ``polygon`` over the frame."""
    poly = item.get("polygon_norm")
    if isinstance(poly, list) and len(poly) >= 3:
        return [_clamp_pt(p) for p in poly[:64]]
    poly = item.get("polygon")
    if isinstance(poly, list) and len(poly) >= 3 and w > 0 and h > 0:
        return [_norm(p, w, h) for p in poly[:64]]
    return None


def _px_per_ft(result: dict) -> float:
    """The model's own pixels per foot of the drawing (its ``px_per_ft``, else its frame's px_per_pt at its scale), 0 when unknown."""
    try:
        v = float(result.get("px_per_ft") or 0)
        if v > 0:
            return v
        ppt, scale = float((result.get("frame") or {}).get("px_per_pt") or 0), float(result.get("scale_ft_per_in") or 0)
        return (ppt * _assumed_frame_scale(result)) * 72.0 / scale if ppt > 0 and scale > 0 else 0.0
    except (TypeError, ValueError):
        return 0.0


# The model's length of a run over the length of the line it drew for it, both in the model's own frame and scale. Rigid
# duct and pipe measure along their line (1.0). A flex run is measured along the curve drawn on the sheet while its line is
# the straight chord between its ends, about half as long (live 2026-12-14: Flex 18.45 LF on the sheet, 39.1 LF from the
# model). Above LENGTH_FACTOR_MIN the factor rides the shape (origin.hvac.length_factor) and the quantity computer
# (lib/shapeMetrics.js) applies it on every recompute, so the condition carries the model's length.
LENGTH_FACTOR_MIN, LENGTH_FACTOR_MAX = 1.02, 5.0


def line_ft(line_px: list, px_per_ft: float) -> float | None:
    """The length of the line drawn for a run, in feet at the model's scale (what the sheet measures it as before any factor)."""
    try:
        return sum(((b[0] - a[0]) ** 2 + (b[1] - a[1]) ** 2) ** 0.5 for a, b in zip(line_px, line_px[1:])) / px_per_ft
    except (TypeError, ValueError, ZeroDivisionError, IndexError):
        return None


def length_factor(length_ft, line_px: list, px_per_ft: float) -> float | None:
    try:
        f = float(length_ft) / line_ft(line_px, px_per_ft)
    except (TypeError, ValueError, ZeroDivisionError, IndexError):
        return None
    return round(f, 4) if LENGTH_FACTOR_MIN < f <= LENGTH_FACTOR_MAX else None


def sheet_lf(row: dict) -> float | None:
    """What one run's shape carries on the sheet, in LF: its traced line times its length factor (the model's length) when
    the run has one, else the traced line alone (lib/shapeMetrics.js computes the same from the shape). None when unknown."""
    if row.get("length_factor") and isinstance(row.get("length_model_ft"), (int, float)):
        return float(row["length_model_ft"])
    return row.get("line_ft") if isinstance(row.get("line_ft"), (int, float)) else None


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
    """A kept answer -> {'runs': [...], 'markers': [...], 'skipped': {why: n}}: rows for candidates.register, and how many
    items could not become a row, by reason (said to the person, never dropped silently). Every row carries ``condition``
    (CONDITIONS key), ``condition_name`` (System x Size for duct/pipe, '<System> — Needs size' when unlabeled), ``measure_kind``,
    ``label``, ``confidence``, ``review`` / ``review_note`` and, for a run, ``length_model_ft`` (+ ``sheet_metal_sf`` when present)."""
    w, h = _frame(result)
    if w <= 0 or h <= 0:
        raise HvacModelError(422, "the HVAC model did not say how big the page is; run it again")
    runs, markers, skipped = [], [], {}

    def skip(why: str) -> None:
        # never silent (live 2026-12-14: 2 of the model's objects were not added and nothing said so)
        skipped[why] = skipped.get(why, 0) + 1

    for it in result.get("items") or []:
        kind = it.get("label")
        if kind not in CONDITIONS:
            skip(NOT_PLACED.get(kind) or "a kind of item the takeoff does not book")
            continue
        a = it.get("attrs") or {}
        conf = float(it.get("confidence") if it.get("confidence") is not None else 1.0)
        size = clean_size(a.get("attached_size"))
        reason = str(a.get("review_reason") or "")
        service = None
        if kind == "pipe":
            original = size
            size, service = pipe_dimension(original)
            if not service and reason.startswith("pipe_service_only="):
                _, service = pipe_dimension(reason.split(";", 1)[0].split("=", 1)[1])
            if original and size is None:
                reason = ("pipe_service_only=" + service) if service else "invalid_pipe_size"
        if kind in SIZED_KINDS and reason.startswith("size_conflict="):
            size = None
        missing_size = kind in SIZED_KINDS and size is None
        reason = reason or ("unlabeled_size_verify" if missing_size else "")
        review = bool(a.get("review")) or conf < LOW_CONFIDENCE or missing_size
        label = _label(it, size) + (" (check)" if review else "")
        cond_name = condition_name(kind, size, system_of(a))
        measure_kind = CONDITIONS[kind][1]
        sm_sf = it.get("sheet_metal_sf") if it.get("sheet_metal_sf") is not None else a.get("sheet_metal_sf")
        row = {"condition": kind, "condition_name": cond_name, "measure_kind": measure_kind,
               "label": label, "confidence": conf, "review": review,
               **({"review_note": review_text(reason, conf)} if review else {}),
               **({"size": size} if size else {}),
               **({"service": service} if service else {}),
               **({"sheet_metal_sf": float(sm_sf)} if not missing_size and isinstance(sm_sf, (int, float)) else {}),
               **({"tag": a["attached_tag"]} if a.get("attached_tag") else {}),
               **({"cfm": a["attached_cfm"]} if isinstance(a.get("attached_cfm"), (int, float)) else {})}
        if missing_size and kind != "pipe" and (hint := duct_suggestion(reason)):
            row["review_note"] += " · " + hint
        outline = _outline(it, w, h)
        if outline:
            row["outline_norm"] = outline   # the object as drawn (the model's own overlay fills this); display only
        if measure_kind == "linear":
            line = it.get("line_norm") or it.get("line")
            if not (isinstance(line, list) and len(line) >= 2):
                skip(NO_LINE)
                continue
            pts = [_clamp_pt(p) for p in line] if it.get("line_norm") else [_norm(p, w, h) for p in line]
            if all(p == pts[0] for p in pts):
                skip("its line has no length")
                continue
            row["points_norm"] = pts
            ppf = _px_per_ft(result)
            line_px = [[float(p[0]) * w, float(p[1]) * h] for p in line] if it.get("line_norm") else line
            if it.get("length_ft") is not None:
                row["length_model_ft"] = it["length_ft"]
                f = length_factor(it["length_ft"], line_px, ppf) if ppf > 0 else None
                if f:
                    row["length_factor"] = f
            lf = line_ft(line_px, ppf) if ppf > 0 else None
            if lf:
                row["line_ft"] = round(lf, 4)   # the traced line at the model's scale (sheet_lf: what the shape carries)
            if missing_size:
                row["estimate_checks"] = ["missing_size"]
            runs.append(row)
        else:
            b = it.get("box")
            bn = it.get("box_norm") if isinstance(it.get("box_norm"), list) and len(it["box_norm"]) == 4 else None
            if bn is None and isinstance(b, list) and len(b) >= 4:
                bn = _norm([b[0], b[1]], w, h) + _norm([b[2], b[3]], w, h)
            if bn is not None and bn[0] < bn[2] and bn[1] < bn[3]:
                row["box_norm"] = [round(_clamp(float(v)), 6) for v in bn]   # drawn as the object's box, not a pin
            if bn is not None:
                row["center_norm"] = [round(_clamp((float(bn[0]) + float(bn[2])) / 2), 6), round(_clamp((float(bn[1]) + float(bn[3])) / 2), 6)]
            elif isinstance(it.get("line"), list) and it["line"]:
                mid = it["line"][len(it["line"]) // 2]
                row["center_norm"] = _norm(mid, w, h)
            else:
                skip("the model sent no position for it")
                continue
            markers.append(row)
    return {"runs": runs, "markers": markers, "skipped": skipped}
