"""Client for Kentucky AI's hosted Fire Suppression & Sprinkler model (Beta) + toggleable NFPA 13 coverage add-on.

Mirrors ``hvac_model.py`` and ``floor_model.py``: sends ONE page extracted from the project's source PDF to
``{platform}/api/ka/v1/models/<sprinkler slug>/jobs``, keeps the job id in the project's annotations
(``_sprinkler_model_jobs``), caches finished results beside the project (``index/sprinkler_model/<job>.json``),
turns detected sprinkler heads and drawn piping into Suggested shapes, and supports the toggleable
**Sprinkler Head Coverage (NFPA 13)** add-on (via ``include_coverage`` on ``/jobs`` and stateless ``/coverage``
recalculation when hazard class or heads change).
"""
from __future__ import annotations

import json
import logging
import math
import re
import time
from pathlib import Path

import httpx

import floor_model

JOBS_KEY = "_sprinkler_model_jobs"
COVERAGE_PREFS_KEY = "_sprinkler_coverage_prefs"
JOB_TTL_S = 7 * 24 * 3600
TIMEOUT_S = 30.0
START_TIMEOUT_S = 250.0
MAX_JOBS = 200
PUBLISH_VERSION = 2
LOW_CONFIDENCE = 0.55

NOT_ON_ACCOUNT = "the Fire Suppression model is not on this company's Kentucky AI account (add it from the Marketplace)"

# NFPA 13 hazard protection limits: (max_area_sf, max_spacing_ft)
HAZARD_LIMITS: dict[str, tuple[float, float]] = {
    "light_hazard": (225.0, 15.0),
    "ordinary_hazard": (130.0, 15.0),
    "extra_hazard": (100.0, 12.0),
    "esfr_ec_storage": (196.0, 14.0),
}
HAZARD_ALIASES: dict[str, str] = {
    "lh": "light_hazard",
    "light": "light_hazard",
    "light_hazard": "light_hazard",
    "oh": "ordinary_hazard",
    "oh1": "ordinary_hazard",
    "oh2": "ordinary_hazard",
    "ordinary": "ordinary_hazard",
    "ordinary_1": "ordinary_hazard",
    "ordinary_2": "ordinary_hazard",
    "ordinary_hazard": "ordinary_hazard",
    "eh": "extra_hazard",
    "eh1": "extra_hazard",
    "eh2": "extra_hazard",
    "extra": "extra_hazard",
    "extra_1": "extra_hazard",
    "extra_2": "extra_hazard",
    "extra_hazard": "extra_hazard",
    "esfr": "esfr_ec_storage",
    "esfr_storage": "esfr_ec_storage",
    "esfr_ec_storage": "esfr_ec_storage",
    "storage": "esfr_ec_storage",
}
PLATFORM_HAZARD_MAP: dict[str, str] = {
    "light_hazard": "light",
    "ordinary_hazard": "ordinary",
    "extra_hazard": "extra",
    "esfr_ec_storage": "esfr",
}

try:
    from kentucky_ai import PaidFeatureLocked as _Locked
except Exception:  # noqa: BLE001
    class _Locked(Exception):
        pass


class SprinklerModelError(Exception):
    def __init__(self, status: int, message: str):
        super().__init__(message)
        self.status = status


def normalize_hazard_class(hazard_class: str | None) -> str:
    if not hazard_class:
        return "ordinary_hazard"
    key = str(hazard_class).strip().lower().replace("-", "_").replace(" ", "_")
    return HAZARD_ALIASES.get(key, "ordinary_hazard")


def platform_hazard_class(hazard_class: str | None) -> str:
    """Canonical short hazard token accepted by Kentucky AI's hosted sprinkler /jobs API."""
    return PLATFORM_HAZARD_MAP.get(normalize_hazard_class(hazard_class), "ordinary")


def mode() -> str:
    try:
        import kentucky_ai
        return "gateway" if kentucky_ai.has("hosted_models") else "off"
    except Exception:  # noqa: BLE001
        return "off"


ABSENT_RECHECK_S = 600.0
_ABSENT: dict = {"until": 0.0}
AVAILABLE_UP_S, AVAILABLE_DOWN_S, AVAILABLE_PROBE_S = 300.0, 120.0, 4.0
_AVAILABLE: dict = {"ok": None, "until": 0.0}


def not_on_account() -> bool:
    return time.monotonic() < _ABSENT["until"]


def configured() -> bool:
    return mode() != "off" and not not_on_account()


def note_absent(status: int = 404) -> None:
    _ABSENT["until"] = time.monotonic() + ABSENT_RECHECK_S
    _AVAILABLE.update(ok=False, until=_ABSENT["until"])
    logging.getLogger("spline").debug("the Fire Suppression model is not on this account (HTTP %s on %s)", status, SPRINKLER_SLUG())


def forget_state() -> None:
    _ABSENT["until"] = 0.0
    _AVAILABLE.update(ok=None, until=0.0)


def SPRINKLER_SLUG() -> str:  # noqa: N802
    import claude
    return claude.model_slug("sprinkler", "kai-sprinkler-detector")


def _client(transport: httpx.BaseTransport | None = None) -> httpx.Client:
    if mode() == "off":
        raise SprinklerModelError(503, "the Fire Suppression model is not set up on this workspace")
    import ai_context
    import claude
    headers = {"Authorization": "Bearer " + claude.hosted_token(), **ai_context.headers()}
    return httpx.Client(base_url=f"{claude.hosted_url()}/{SPRINKLER_SLUG()}", timeout=TIMEOUT_S, transport=transport, headers=headers)


def _send(transport, method: str, path: str, **kw) -> httpx.Response:
    with _client(transport) as c:
        r = c.request(method, path, **kw)
    if r.status_code in (401, 403):
        import ka_account
        if ka_account.expired_token(r.status_code, r) and ka_account.refreshed_token():
            with _client(transport) as c:
                r = c.request(method, path, **kw)
    return r


def _locked(r: httpx.Response):
    import kentucky_ai
    try:
        kentucky_ai.forget()
    except Exception:  # noqa: BLE001
        pass
    if r.status_code == 401:
        return kentucky_ai.PaidFeatureLocked("hosted_models", signed_in=False)
    return kentucky_ai.refusal_from("hosted_models", r)


def _raise(r: httpx.Response) -> None:
    if r.status_code < 400:
        return
    if r.status_code in (401, 402, 403):
        raise _locked(r)
    try:
        err = r.json().get("error") or {}
    except ValueError:
        err = {}
    msg = err.get("message") or f"the Fire Suppression model service returned {r.status_code}"
    raise SprinklerModelError(502 if r.status_code >= 500 else r.status_code, msg)


def start(
    source_pdf: Path,
    page: int,
    ft_per_in: float | None = None,
    transport=None,
    project_id: str | None = None,
    *,
    include_coverage: bool = True,
    hazard_class: str | None = None,
) -> dict:
    """Submit a single PDF page to the hosted Fire Suppression model (/jobs)."""
    data = floor_model.page_pdf(source_pdf, page)
    t0 = time.monotonic()
    params = {
        "page": "0",
        "include_full_system": "true",
        "include_coverage": "true" if include_coverage else "false",
    }
    if ft_per_in is not None and float(ft_per_in) > 0:
        params["ft_per_in"] = f"{float(ft_per_in):.6f}"
    if hazard_class:
        params["hazard_class"] = platform_hazard_class(hazard_class)
    r = _send(transport, "POST", "/jobs", content=data, params=params, headers={"Content-Type": "application/pdf"}, timeout=START_TIMEOUT_S)
    if r.status_code == 404:
        note_absent(404)
        raise SprinklerModelError(404, NOT_ON_ACCOUNT)
    _raise(r)
    out = r.json()
    if out.get("deduplicated") is False and "charged_usd" in out:
        _log(out["charged_usd"], int((time.monotonic() - t0) * 1000), project_id, out.get("model_version") or out.get("model"))
    return out


def status(job_id: str, transport=None) -> dict:
    r = _send(transport, "GET", f"/jobs/{job_id}")
    _raise(r)
    return r.json()


def remote_coverage(
    heads_norm: list[list[float]],
    page_wh_pt: tuple[float, float],
    pt_per_ft: float,
    hazard_class: str = "ordinary_hazard",
    transport=None,
) -> dict:
    """Ask the hosted Fire Suppression service's stateless /coverage add-on endpoint for bounded Voronoi coverage."""
    body = {
        "inputs": {
            "heads_norm": heads_norm,
            "page_wh_pt": [float(page_wh_pt[0]), float(page_wh_pt[1])],
            "pt_per_ft": float(pt_per_ft),
            "hazard_class": platform_hazard_class(hazard_class),
        }
    }
    r = _send(transport, "POST", "/coverage", json=body)
    if r.status_code == 404:
        raise SprinklerModelError(404, "coverage add-on route is unavailable on the hosted model")
    _raise(r)
    return r.json().get("coverage_qa") or {}


def compute_local_coverage(
    heads_norm: list[list[float]],
    page_wh_pt: tuple[float, float],
    pt_per_ft: float,
    hazard_class: str = "ordinary_hazard",
) -> dict:
    """Pure-Python NFPA 13 spacing & circular reach fallback so the coverage add-on works offline too."""
    hz = normalize_hazard_class(hazard_class)
    max_area_sf, max_spacing_ft = HAZARD_LIMITS.get(hz, (130.0, 15.0))
    half_spacing_ft = round(0.5 * max_spacing_ft, 2)
    equiv_radius_ft = round(math.sqrt(max_area_sf / math.pi), 2)
    pw, ph = float(page_wh_pt[0]), float(page_wh_pt[1])
    limits = {
        "max_area_sf": max_area_sf,
        "max_spacing_ft": max_spacing_ft,
        "half_spacing_ft": half_spacing_ft,
        "equiv_radius_ft": equiv_radius_ft,
    }
    n = len(heads_norm)
    if n == 0 or pt_per_ft <= 0 or pw <= 0 or ph <= 0:
        return {
            "head_count": 0,
            "hazard_class": hz,
            "limits": limits,
            "nn_spacing_ft": {"min": 0.0, "median": 0.0, "p95": 0.0, "max": 0.0},
            "coverage_sf": {"total_protected_sf": 0.0, "median_per_head_sf": 0.0, "p95_per_head_sf": 0.0},
            "cold_soldering_lt_6ft": 0,
            "cold_soldering_pairs": [],
            "over_spaced_count": 0,
            "over_spaced_heads": [],
            "over_area_count": 0,
            "over_area_heads": [],
            "polygons": [],
        }

    pts_ft = [(float(p[0]) * pw / pt_per_ft, float(p[1]) * ph / pt_per_ft) for p in heads_norm]
    nn_vals: list[float] = []
    cold_pairs: list[dict] = []
    over_spaced: list[dict] = []

    for i in range(n):
        best = float("inf")
        for j in range(n):
            if i == j:
                continue
            d = math.hypot(pts_ft[i][0] - pts_ft[j][0], pts_ft[i][1] - pts_ft[j][1])
            if d < best:
                best = d
            if j > i and d < 6.0 - 1e-4:
                cold_pairs.append({
                    "h1": i,
                    "h2": j,
                    "dist_ft": round(d, 2),
                    "p1_norm": [round(float(heads_norm[i][0]), 6), round(float(heads_norm[i][1]), 6)],
                    "p2_norm": [round(float(heads_norm[j][0]), 6), round(float(heads_norm[j][1]), 6)],
                })
        nn_i = 0.0 if best == float("inf") else best
        nn_vals.append(nn_i)
        if n > 1 and nn_i > max_spacing_ft + 0.5:
            over_spaced.append({
                "head_idx": i,
                "nn_ft": round(nn_i, 2),
                "norm": [round(float(heads_norm[i][0]), 6), round(float(heads_norm[i][1]), 6)],
            })

    r_pt = equiv_radius_ft * pt_per_ft
    r_nx = round(r_pt / pw, 6)
    r_ny = round(r_pt / ph, 6)
    polygons: list[dict] = []
    for i, p in enumerate(heads_norm):
        nx, ny = float(p[0]), float(p[1])
        nn_i = nn_vals[i]
        status_str = "ok"
        if n > 1 and nn_i < 6.0:
            status_str = "cold_solder"
        elif n > 1 and nn_i > max_spacing_ft + 0.5:
            status_str = "over_spaced"
        verts_norm = [
            [round(nx + r_nx * math.cos(2 * math.pi * k / 24), 6), round(ny + r_ny * math.sin(2 * math.pi * k / 24), 6)]
            for k in range(24)
        ]
        polygons.append({
            "head_idx": i,
            "area_sf": round(max_area_sf, 1),
            "nn_ft": round(nn_i, 2),
            "status": status_str,
            "center_norm": [round(nx, 6), round(ny, 6)],
            "radius_ft": equiv_radius_ft,
            "radius_norm_x": r_nx,
            "radius_norm_y": r_ny,
            "verts_norm": verts_norm,
        })

    s_nn = sorted(nn_vals)
    med = s_nn[len(s_nn) // 2] if s_nn else 0.0
    p95 = s_nn[min(len(s_nn) - 1, int(0.95 * (len(s_nn) - 1)))] if s_nn else 0.0
    return {
        "head_count": n,
        "hazard_class": hz,
        "limits": limits,
        "nn_spacing_ft": {
            "min": round(s_nn[0], 2) if s_nn else 0.0,
            "median": round(med, 2),
            "p95": round(p95, 2),
            "max": round(s_nn[-1], 2) if s_nn else 0.0,
        },
        "coverage_sf": {
            "total_protected_sf": round(n * max_area_sf, 0),
            "median_per_head_sf": round(max_area_sf, 1),
            "p95_per_head_sf": round(max_area_sf, 1),
        },
        "cold_soldering_lt_6ft": len(cold_pairs),
        "cold_soldering_pairs": cold_pairs[:200],
        "over_spaced_count": len(over_spaced),
        "over_spaced_heads": over_spaced[:200],
        "over_area_count": 0,
        "over_area_heads": [],
        "polygons": polygons,
    }


def _log(usd: float, latency_ms: int, project_id: str | None, model_version: str | None = None) -> None:
    import ai_context
    import ai_log
    ai_log.log_call(
        model=str(model_version or "sprinklers-v4.2")[:80],
        kind="sprinkler_model",
        project_id=project_id,
        user=ai_context.USER.get() or None,
        latency_ms=latency_ms,
        usd=float(usd or 0.0),
    )


def charged(ann: dict, job_id: str, st: dict, project_id: str | None) -> bool:
    rec = (ann.get(JOBS_KEY) or {}).get(job_id)
    if rec is None or "charged_usd" not in st or rec.get("charged_usd") is not None:
        return False
    rec["charged_usd"] = float(st["charged_usd"] or 0.0)
    _log(
        rec["charged_usd"],
        int(max(0.0, time.time() - float(rec.get("created") or time.time())) * 1000),
        project_id,
        st.get("model_version") or (st.get("model") or {}).get("version"),
    )
    return True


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
        jobs[job_id]["added"] = prior["added"]
    if prior.get("charged_usd") is not None:
        jobs[job_id]["charged_usd"] = prior["charged_usd"]


def latest(ann: dict, sheet_id: str, owner=None) -> tuple[str | None, dict | None]:
    jobs = [
        (rec.get("created", 0), jid, rec)
        for jid, rec in (ann.get(JOBS_KEY) or {}).items()
        if rec.get("sheet_id") == sheet_id
    ]
    mine = [j for j in jobs if owner is None or j[2].get("owner") == owner]
    pick = max(mine, key=lambda j: j[0]) if mine else (max(jobs, key=lambda j: j[0]) if jobs else None)
    return (pick[1], pick[2]) if pick else (None, None)


def cache_path(project_dir: Path, job_id: str) -> Path:
    return Path(project_dir) / "index" / "sprinkler_model" / (re.sub(r"[^A-Za-z0-9_-]", "_", job_id)[:64] + ".json")


def cached(project_dir: Path, job_id: str) -> dict | None:
    try:
        got = json.loads(cache_path(project_dir, job_id).read_text())
    except (OSError, ValueError):
        return None
    return got if isinstance(got, dict) and got.get("publish_version") == PUBLISH_VERSION else None


def keep(project_dir: Path, job_id: str, st: dict) -> dict:
    keys = (
        "schema", "model_version", "frame", "page_pt", "rotation", "pt_per_ft",
        "sprinklers", "items", "summary", "scope_split", "head_types",
        "pipe_network", "specialties_and_schedule", "coverage_qa", "bom_and_rfis",
    )
    got = {k: st[k] for k in keys if k in st}
    if "model_version" not in got:
        if isinstance(st.get("model"), dict) and st["model"].get("version"):
            got["model_version"] = str(st["model"]["version"])
        elif st.get("schema"):
            got["model_version"] = str(st["schema"])
    got["publish_version"] = PUBLISH_VERSION
    path = cache_path(project_dir, job_id)
    try:
        path.parent.mkdir(parents=True, exist_ok=True)
        tmp = path.with_suffix(".tmp")
        tmp.write_text(json.dumps(got))
        tmp.replace(path)
    except OSError:
        logging.getLogger("spline").warning("could not cache sprinkler model answer for %s", job_id, exc_info=True)
    return got


def _clamp(v: float) -> float:
    return min(1.0, max(0.0, float(v)))


def _head_condition_name(subtype: str, scope: str) -> str:
    clean = str(subtype or "sprinkler_head").replace("sprinkler_", "").replace("_", " ").strip().title()
    base = "Sprinkler heads" if clean.lower() in ("", "head", "sprinkler head") else f"Sprinkler heads — {clean}"
    return f"{base} (Demo)" if scope == "demo" else base


def _frame_dims(result: dict) -> tuple[float, float]:
    frame = result.get("frame") or {}
    w = float(frame.get("width_px") or 0)
    h = float(frame.get("height_px") or 0)
    if w > 0 and h > 0:
        return w, h
    pt = result.get("page_pt")
    if isinstance(pt, (list, tuple)) and len(pt) >= 2 and float(pt[0]) > 0 and float(pt[1]) > 0:
        return float(pt[0]), float(pt[1])
    return 0.0, 0.0


def rows(result: dict) -> dict:
    """Convert a kept Fire Suppression result into candidates.register markers & pipe runs."""
    markers: list[dict] = []
    runs: list[dict] = []
    fw, fh = _frame_dims(result)

    raw_heads = result.get("sprinklers") or []
    for h in raw_heads:
        cn = h.get("center_norm")
        if not (isinstance(cn, list) and len(cn) >= 2):
            continue
        conf = float(h.get("conf") if h.get("conf") is not None else 1.0)
        scope = str(h.get("scope") or "new")
        subtype = str(h.get("subtype") or "sprinkler_head")
        review = conf < LOW_CONFIDENCE
        label = (h.get("schedule_mark") or subtype.replace("sprinkler_", "").replace("_", " ").title() or "Sprinkler")
        if review:
            label = f"{label} (check)"
        markers.append({
            "condition": subtype,
            "condition_name": _head_condition_name(subtype, scope),
            "measure_kind": "count",
            "label": label,
            "confidence": conf,
            "review": review,
            "scope": scope,
            "center_norm": [round(_clamp(cn[0]), 6), round(_clamp(cn[1]), 6)],
        })

    for it in result.get("items") or []:
        if not isinstance(it, dict):
            continue
        is_linear = it.get("kind") == "linear" or isinstance(it.get("verts_norm"), list) or isinstance(it.get("line"), list)
        if is_linear:
            vn = it.get("verts_norm")
            if isinstance(vn, list) and len(vn) >= 2:
                pts = [[round(_clamp(p[0]), 6), round(_clamp(p[1]), 6)] for p in vn]
            elif isinstance(it.get("line"), list) and len(it["line"]) >= 2 and fw > 0 and fh > 0:
                pts = [[round(_clamp(float(p[0]) / fw), 6), round(_clamp(float(p[1]) / fh), 6)] for p in it["line"]]
            else:
                continue
            if all(p == pts[0] for p in pts):
                continue
            a = it.get("attrs") or {}
            sz = str(a.get("size_label") or "").strip()
            if not sz and a.get("size_in") not in (None, ""):
                sz = f'{a["size_in"]:g}"' if isinstance(a["size_in"], (int, float)) else str(a["size_in"]).strip()
            cond_name = f"Sprinkler pipe {sz}" if sz else "Sprinkler pipe — Needs size"
            raw_conf = it.get("conf") if it.get("conf") is not None else it.get("confidence")
            runs.append({
                "condition": "sprinkler_pipe",
                "condition_name": cond_name,
                "measure_kind": "linear",
                "label": sz or "Sprinkler pipe",
                "confidence": float(raw_conf if raw_conf is not None else 0.9),
                "review": not bool(sz),
                "points_norm": pts,
                **({"length_model_ft": float(it["length_ft"])} if it.get("length_ft") is not None else {}),
            })
        elif not raw_heads:
            # Fallback when the platform response only carries normalized/pixel count items without a top-level `sprinklers` array
            cn = it.get("center_norm")
            if not (isinstance(cn, list) and len(cn) >= 2):
                b = it.get("box")
                if isinstance(b, list) and len(b) >= 4 and fw > 0 and fh > 0:
                    cn = [(float(b[0]) + float(b[2])) / (2.0 * fw), (float(b[1]) + float(b[3])) / (2.0 * fh)]
                else:
                    continue
            a = it.get("attrs") or {}
            raw_conf = it.get("conf") if it.get("conf") is not None else it.get("confidence")
            conf = float(raw_conf if raw_conf is not None else 1.0)
            scope = str(a.get("scope") or "new")
            subtype = str(a.get("head_type_group") or it.get("label") or "sprinkler_head")
            review = bool(a.get("review")) or conf < LOW_CONFIDENCE
            label = str(a.get("schedule_mark") or subtype.replace("sprinkler_", "").replace("_", " ").title() or "Sprinkler")
            if review:
                label = f"{label} (check)"
            markers.append({
                "condition": subtype,
                "condition_name": _head_condition_name(subtype, scope),
                "measure_kind": "count",
                "label": label,
                "confidence": conf,
                "review": review,
                "scope": scope,
                "center_norm": [round(_clamp(cn[0]), 6), round(_clamp(cn[1]), 6)],
            })

    return {"runs": runs, "markers": markers}
