"""Auto-capture of takeoff regions as labeled training rows — the growing
corpus for a future local Division-9 model. Two tiers ride the estimator's
existing actions (never a separate "capture" step):

- autosave → PROVISIONAL rows (`origin_event:"autosave"`, `reviewed:false`) —
  hash-gated per shape, so a drawn takeoff is banked even if the session never
  reaches commit; a vanished shape leaves a deletion record.
- commit   → CERTIFIED rows (`origin_event:"commit"`, `reviewed:true`) with the
  exploded supporting-materials assembly. Draft = pencil, committed = ink —
  mirrored in the data layer. Training consumers filter on `reviewed`.

Every region drawn under a condition becomes one (geometry → label) pair, where
the label IS the condition (finish + substrate + the derived assembly).

The "matrix" framing: `verts_norm` is WHERE on the sheet (the grid coordinates);
the condition + assembly is the ANSWER. The image grid itself is materialized
later, on demand, by the region-render primitive — we store coordinates, not
duplicated pixels.

Pricing NEVER enters here — `EstimateLine` is quantities-only by construction, so
the corpus stays dollar-free, consistent with the financials-out rule.
"""
from __future__ import annotations
import durable

import hashlib
from agent_runtime.calibration import uniform_upp, uniform_upp_of, shape_upp
import json
import logging
import os
import re
import threading
from datetime import datetime, timezone
from typing import Any, Optional

import store

_log = logging.getLogger("spline.capture")


def _bbox(verts: list) -> list[float]:
    if not verts:
        return [0.0, 0.0, 0.0, 0.0]
    xs = [p[0] for p in verts]
    ys = [p[1] for p in verts]
    return [min(xs), min(ys), max(xs), max(ys)]


def _labels_path(project_id: str):
    return store.PROJECTS_DIR / project_id / "takeoff_labels.jsonl"


def _mirror_files(project_id: str, dst_dir: str) -> None:
    """Whole-file atomic copy of the label file (+ a one-time project.json) into
    a synced share folder — never live appends into a sync folder (append churn
    breeds conflict copies)."""
    src = _labels_path(project_id)
    os.makedirs(dst_dir, exist_ok=True)
    dst = os.path.join(dst_dir, "takeoff_labels.jsonl")
    tmp = dst + ".tmp"
    with open(src, "rb") as fin, open(tmp, "wb") as fout:
        fout.write(fin.read())
    durable.replace(tmp, dst)   # atomic — the sync client sees one consistent file
    meta = os.path.join(dst_dir, "project.json")
    if not os.path.exists(meta):
        rec = store.get_project(project_id) or {}
        with open(meta, "w") as fh:
            json.dump({"id": project_id, "name": rec.get("name", ""),
                       "gc": rec.get("gc", "")}, fh)


# A synced cloud-drive share can wedge at the KERNEL level — a dataless-file
# open() that never returns while fileproviderd stalls. That froze prod on
# 2026-07-13: a mirror listdir hung inside the async autosave path and took the
# whole event loop (Cloudflare 524) with it. So no caller ever touches a share
# path directly: every share operation runs on an expendable daemon thread with
# a wall-clock cap, and the semaphore is the strand budget — at most this many
# threads may sit wedged before further attempts skip outright. A stranded
# thread frees its slot on its own if the share ever recovers.
_SHARE_STRANDS = threading.Semaphore(3)
_TIMED_OUT = object()


def _share_timeout() -> float:
    try:
        return float(os.environ.get("SPLINE_MIRROR_TIMEOUT_S", "") or 15.0)
    except ValueError:
        return 15.0


def _bounded_share_call(label: str, fn, default):
    """Run a share-touching fn on a daemon thread, capped at the mirror
    timeout. Returns fn()'s value (or re-raises its exception) when it finishes
    in time; returns `default` when it is still stuck past the cap or the
    strand budget is spent."""
    if not _SHARE_STRANDS.acquire(blocking=False):
        _log.warning("mirror %s skipped: share strand budget exhausted", label)
        return default
    cell: dict = {}

    def work():
        try:
            cell["value"] = fn()
        except BaseException as e:  # carried back to the caller below
            cell["error"] = e
        finally:
            _SHARE_STRANDS.release()

    t = threading.Thread(target=work, daemon=True, name=f"capture-mirror:{label}")
    t.start()
    t.join(_share_timeout())
    if t.is_alive():
        _log.warning("mirror %s abandoned: share unresponsive after %.1fs", label, _share_timeout())
        return default
    if "error" in cell:
        raise cell["error"]
    return cell["value"]


def _mirror_unbounded(project_id: str) -> None:
    root = os.environ.get("SPLINE_CAPTURE_MIRROR_DIR", "").strip()
    if not root or not os.path.isdir(root):
        return
    if not _labels_path(project_id).exists():
        return
    _mirror_files(project_id, os.path.join(root, project_id))


def _mirror(project_id: str) -> None:
    """Durability mirror: copy the project's label file into a synced business
    share (e.g. a synced company drive) when SPLINE_CAPTURE_MIRROR_DIR is
    set. Corpus rows are dollar-free by construction, so the share placement is
    safe. Best-effort: the mirror must never fail a capture — nor stall it (the
    isdir check itself can hang on a wedged share, hence the bounded call)."""
    if not os.environ.get("SPLINE_CAPTURE_MIRROR_DIR", "").strip():
        return
    _bounded_share_call("flat", lambda: _mirror_unbounded(project_id), None)


# --- per-job mirror: file the corpus WITH the job in the estimates share -------

# Legal/boilerplate tokens that don't identify a GC or a job — stripped before
# matching so "Acme Group" finds "Acme Group Inc" and "acme/birch" is
# recognized as touching both "Acme Construction Group" and "Birch
# Commercial Development" (folder names are matched as they exist, typos and all).
_NOISE_TOKENS = {
    "inc", "llc", "co", "corp", "corporation", "company", "companies", "group",
    "construction", "constructors", "contractors", "contracting", "builders",
    "building", "development", "developers", "commercial", "services",
    "solutions", "the", "and", "of",
}


def _tokens(s: str) -> frozenset:
    return frozenset(re.findall(r"[a-z0-9]+", (s or "").lower()))


def _core(s: str) -> frozenset:
    t = _tokens(s)
    return (t - _NOISE_TOKENS) or t


def _sanitize_segment(s: str) -> str:
    """A folder name a synced share will accept: no path or reserved
    characters, no leading/trailing dots or spaces."""
    return re.sub(r"\s+", " ", re.sub(r'[\\/:*?"<>|#%]+', " ", s or "")).strip(" .")


def _match_or_new(parent: str, label: str, create: bool) -> tuple[Optional[str], str]:
    """Find the ONE existing folder under `parent` that means `label`, else
    (optionally) create a fresh one. Deliberately conservative: a wrong guess
    files training data into another GC's or another job's folder, so several
    plausible folders resolve to None — never a coin flip. Match order: full
    token equality, then subset in either direction (label core within folder
    tokens catches "Acme Group" → "Acme Group Inc"; folder core within label
    tokens catches abbreviated folders)."""
    try:
        entries = [e for e in os.listdir(parent)
                   if not e.startswith(".") and os.path.isdir(os.path.join(parent, e))]
    except OSError:
        return None, "unreadable"
    want_full, want_core = _tokens(label), _core(label)
    exact = [e for e in entries if _tokens(e) == want_full]
    if len(exact) == 1:
        return exact[0], "exact"
    qualified = [e for e in entries
                 if want_core <= _tokens(e) or _core(e) <= want_full]
    if len(qualified) == 1:
        # A compound label ("acme/birch") can strongly match one folder on
        # a subset of its tokens while the leftover tokens name ANOTHER real
        # folder — that's two plausible homes, not a match.
        leftover = want_core - _tokens(qualified[0])
        rivals = [e for e in entries if e != qualified[0] and _core(e) & leftover]
        if rivals:
            return None, f"ambiguous ({1 + len(rivals)} folders qualify)"
        return qualified[0], "match"
    if len(qualified) > 1:
        return None, f"ambiguous ({len(qualified)} folders qualify)"
    if not create:
        return None, "no match"
    fresh = _sanitize_segment(label)
    if not fresh:
        return None, "unusable label"
    os.makedirs(os.path.join(parent, fresh), exist_ok=True)
    return fresh, "created"


def _resolve_job_dir(rec: dict, root: str, *, create: bool) -> tuple[Optional[str], str]:
    """Map a project onto "<GC folder>/<job folder>" relative to the estimates
    share root. An explicit rec["job_folder"] pin always wins (the escape hatch
    for ambiguous GCs); otherwise the gc field picks the GC folder and the
    project name picks the job folder, creating either only when nothing
    existing plausibly matches. Returns (relative path, reason)."""
    explicit = (rec.get("job_folder") or "").strip().strip("/")
    if explicit:
        if os.path.isabs(explicit) or ".." in explicit.split("/"):
            return None, "job_folder invalid"
        if create:
            os.makedirs(os.path.join(root, explicit), exist_ok=True)
        return explicit, "explicit"
    gc = (rec.get("gc") or "").strip()
    if gc.lower() in ("", "null", "none", "n/a", "unknown", "tbd"):
        return None, "no gc on project"
    name = (rec.get("name") or "").strip()
    if not name:
        return None, "no project name"
    gc_dir, why = _match_or_new(root, gc, create)
    if gc_dir is None:
        return None, f"gc {why}"
    job_dir, why = _match_or_new(os.path.join(root, gc_dir), name, create)
    if job_dir is None:
        return None, f"job {why}"
    return f"{gc_dir}/{job_dir}", "resolved"


def _job_mirror_roots() -> list[str]:
    """SPLINE_CAPTURE_JOB_MIRROR_ROOT as an ordered list (os.pathsep-joined).
    Estimators may file in DIFFERENT shares (an older
    share and a newer one), so the mirror follows the job to whichever
    share already holds it, and only ever CREATES in the first (primary)
    root. A single-path value keeps its exact historical behavior."""
    raw = os.environ.get("SPLINE_CAPTURE_JOB_MIRROR_ROOT", "")
    return [r.strip() for r in raw.split(os.pathsep) if r.strip()]


def _resolve_job_dir_multi(rec: dict, roots: list[str], *, create: bool) -> tuple[Optional[str], Optional[str], str]:
    """Resolve across roots, priority-ordered: the first root whose EXISTING
    folders match wins — the job's filing home is wherever the estimator
    already made its folder, never a guess. Only when no root matches does
    the primary root create. Explicit job_folder pins are honored in the
    first root where the pinned path exists (a pin names a place, and a place
    is in exactly one share). Returns (root, rel, reason)."""
    live = [r for r in roots if os.path.isdir(r)]
    if not live:
        return None, None, "no mirror root"
    for root in live:
        rel, reason = _resolve_job_dir(rec, root, create=False)
        if rel is None:
            continue
        if reason == "explicit" and not os.path.isdir(os.path.join(root, rel)):
            continue  # pinned path doesn't exist here — maybe in the next share
        return root, rel, reason
    if create:
        rel, reason = _resolve_job_dir(rec, live[0], create=True)
        if rel is not None:
            return live[0], rel, reason
        return None, None, reason
    rel, reason = _resolve_job_dir(rec, live[0], create=False)
    return None, None, reason


def _mirror_job_unbounded(project_id: str) -> None:
    roots = _job_mirror_roots()
    if not roots:
        return
    if not _labels_path(project_id).exists():
        return
    rec = store.get_project(project_id) or {}
    root, rel, _reason = _resolve_job_dir_multi(rec, roots, create=True)
    if not rel:
        return
    _mirror_files(project_id, os.path.join(root, rel, "OpenTakeoff Capture"))


def _mirror_job(project_id: str) -> None:
    """Second mirror: the same label file filed WITH the job — an "OpenTakeoff
    Capture" folder inside the GC's project folder in the estimates share
    (SPLINE_CAPTURE_JOB_MIRROR_ROOT), so one job folder carries plans, bid
    sheet, AND its full takeoff capture set. Same atomic-copy discipline as
    _mirror; best-effort; unresolvable projects (no GC / ambiguous GC) are
    simply skipped — the flat Training-Capture mirror still has them."""
    if not _job_mirror_roots():
        return
    _bounded_share_call("job", lambda: _mirror_job_unbounded(project_id), None)


def resolve_job_dir_bounded(rec: dict, *, create: bool = False) -> Optional[dict]:
    """Job-mirror resolution for API responses — never trusts the share to
    answer. None when no job-mirror root is configured (or the root isn't a
    directory), else {"path", "status"}; a share that hangs past the cap or a
    spent strand budget reports status "share unresponsive" instead of
    blocking the endpoint."""
    roots = _job_mirror_roots()
    if not roots:
        return None

    def resolve():
        if not any(os.path.isdir(r) for r in roots):
            return None
        return _resolve_job_dir_multi(rec, roots, create=create)

    got = _bounded_share_call("resolve", resolve, _TIMED_OUT)
    if got is _TIMED_OUT:
        return {"path": None, "status": "share unresponsive"}
    if got is None:
        return None
    root, rel, reason = got
    # `root` rides along (additive key) so callers can say WHICH share the job
    # filed into — two estimators, two shares, one relative path is ambiguous.
    return {"path": rel, "status": reason, **({"root": root} if root else {})}


def _state_path(project_id: str):
    return store.PROJECTS_DIR / project_id / "takeoff_capture_state.json"


# Non-shape keys in the capture state. Everything else is a shape id → content
# fingerprint (the autosave gate). corr:{sid} gates binder-correction rows,
# prop:{gid}:{lifecycle} gates ai_proposal rows, scale:{sheet}:{shown_ts}:{res}
# gates scale-read rows, meta:{sid} remembers a live shape's gid/origin so its
# eventual autosave_delete record can carry them. Hash keys stay keyed by s.id
# (rekeying would mass re-capture the whole corpus).
_GATE_PREFIXES = ("corr:", "prop:", "scale:", "meta:")


def _read_state(project_id: str) -> dict:
    from collab import workspace
    if workspace.enabled(): return workspace.read_json(_state_path(project_id),{})
    p = _state_path(project_id)
    if not p.exists():
        return {}
    try:
        d = json.loads(p.read_text())
        return d if isinstance(d, dict) else {}
    except (ValueError, OSError):
        return {}


def _write_state(project_id: str, state: dict) -> None:
    from collab import workspace
    if workspace.enabled(): return workspace.write_json(_state_path(project_id),state)
    p = _state_path(project_id)
    p.parent.mkdir(parents=True, exist_ok=True)
    tmp = p.with_suffix(".json.tmp")
    tmp.write_text(json.dumps(state))
    durable.replace(tmp, p)   # atomic, same as annotations


def _fingerprint(s: dict, cond: dict) -> str:
    """Content hash of everything label-relevant on a shape — geometry, role,
    accepted quantities, and the resolved condition label. A condition edit
    (retag, height change) re-fingerprints every shape it labels, so label
    changes re-capture even when the geometry didn't move."""
    sub = cond.get("substrate_other") if cond.get("substrate") == "other" else cond.get("substrate")
    key = (s.get("verts_norm"), s.get("measure_role", "floor_area"), s.get("computed"),
           s.get("height_override"), cond.get("finish_tag"), cond.get("flooring_type"),
           sub, cond.get("height_ft"), cond.get("thickness_in"), cond.get("multiplier"))
    return hashlib.sha1(json.dumps(key, sort_keys=True, default=str).encode(), usedforsecurity=False).hexdigest()


def _label_row(project_id: str, s: dict, cond: dict, upp_by_sheet: dict, ts: str, *,
               actor: str = "", session_id: str = "") -> dict:
    """The shared (geometry → label) core — WHERE + WHAT + the estimator's
    trail. Callers stamp the event fields that distinguish a provisional
    autosave from a certified commit (origin_event / reviewed / commit_seq /
    assembly)."""
    verts = s.get("verts_norm") or []
    sub = cond.get("substrate_other") if cond.get("substrate") == "other" else cond.get("substrate")
    origin = s.get("origin") or {}
    # shape-level phase/area label (additive, "" = unlabeled). Deliberately NOT
    # part of _fingerprint: fingerprints hash the pricing-relevant content, and
    # adding label there would re-hash — and one-time re-capture — the entire
    # existing corpus for a purely organizational field.
    lbl = s.get("label")
    return {
        "ts": ts,
        "project": project_id,
        "sheet": s.get("sheet_id"),
        "shape_id": s.get("id"),
        "shape_gid": s.get("gid"),   # durable identity (v4) — additive; id stays the state key
        "actor": actor,
        "session_id": session_id,
        "measure_role": s.get("measure_role", "floor_area"),
        "verts_norm": verts,                       # WHERE — normalized polygon (scale-free)
        "bbox_norm": _bbox(verts),                 # quick region for the render primitive
        "scale_upp": upp_by_sheet.get(s.get("sheet_id")),
        # the condition = the label (WHAT)
        "finish_tag": cond.get("finish_tag") or "",
        "flooring_type": cond.get("flooring_type") or "unknown",
        "substrate": sub or "",
        "height_ft": cond.get("height_ft"),
        "thickness_in": cond.get("thickness_in"),
        "computed": s.get("computed") or {},       # the SF/LF/EA the estimator accepted
        "shape_label": lbl if isinstance(lbl, str) and lbl.strip() else "",  # phase/area grouping (see note above)
        "origin_method": origin.get("method", "human"),
        # provenance rider INSIDE origin (one-click via "voice_deixis" — a
        # cursor-aimed voice trace). Additive like every v4 field: older
        # rows/shapes simply carry "". Never part of _fingerprint, so adding
        # it re-captures nothing.
        "origin_via": origin.get("via") or "",
        "reviewed": bool(origin.get("reviewed", True)) and not origin.get("agent_correction"),
        "agent_correction": origin.get("agent_correction"),  # delegated edits retain agent authorship
        # v4 — rows carry shape_gid / actor / session_id (+ the ai_proposal row
        # family alongside). v3 added origin_event (autosave provisional vs
        # commit certified); v2 added the model-ready signal below: the vector
        # linework + PDF text the region actually sits on (the strongest
        # features for a vectored plan), and the estimator's decision trail.
        # All additive — older rows/shapes simply omit them, so v3 and v4 rows
        # coexist in one JSONL (consumers key on row_type first).
        "capture_version": 4,
        "text_spans": s.get("text_spans") or [],              # [{t,x,y}] PDF text inside the region (normalized)
        "vector_segs_norm": s.get("vector_segs_norm") or [],  # normalized linework under the region
        "edits": (s.get("edits") or []) + (cond.get("edits") or []),  # correction/decision trail (shape + its condition)
    }


def _content_fp(obj: Any) -> str:
    return hashlib.sha1(json.dumps(obj, sort_keys=True, default=str).encode(), usedforsecurity=False).hexdigest()


def _latency_ms(proposed_ts: Any, accepted_ts: Any) -> Optional[int]:
    """Review latency: proposal shown → human verdict, in ms. None when either
    timestamp is missing/unparseable (older shapes simply omit them)."""
    try:
        p = datetime.fromisoformat(str(proposed_ts).replace("Z", "+00:00"))
        a = datetime.fromisoformat(str(accepted_ts).replace("Z", "+00:00"))
    except (TypeError, ValueError):
        return None
    return int((a - p).total_seconds() * 1000)


def _session_id(ann: dict) -> str:
    sess = ann.get("session")
    return (sess.get("id") or "") if isinstance(sess, dict) else ""


def _shape_meta(s: dict) -> dict:
    """What an eventual autosave_delete record needs to say about this shape —
    kept under meta:{sid} in the capture state while the shape lives."""
    return {k: v for k, v in {
        "gid": s.get("gid"),
        "origin_method": (s.get("origin") or {}).get("method"),
    }.items() if v}


def _correction_rows(project_id: str, ann: dict, state: dict, ts: str, *,
                     actor: str = "", session_id: str = "") -> tuple[list[dict], dict]:
    """First-class binder corrections: shapes whose origin carries a
    `correction` (stamped at Accept when the estimator dragged a vertex or
    reassigned a proposal) become explicit (proposed → accepted) delta rows —
    the cheapest high-signal record for the day a model replaces the heuristic
    proposer. Hash-gated under `corr:{shape_id}` state keys so a correction
    banks exactly once. Returns (rows, state_updates).

    Dual-write note (v4): the ai_proposal family's accepted_with_correction
    rows carry the same delta — this emitter keeps writing for one release so
    downstream consumers migrate on their own clock."""
    conds = {c.get("id"): c for c in (ann.get("conditions") or []) if c.get("id")}
    rows: list[dict] = []
    updates: dict = {}
    for s in (ann.get("shapes") or []):
        sid = s.get("id")
        origin = s.get("origin") or {}
        if origin.get("agent_correction"):
            continue
        corr = origin.get("correction")
        if not sid or not isinstance(corr, dict):
            continue
        fp = _content_fp(corr)
        key = f"corr:{sid}"
        if state.get(key) == fp:
            continue
        proposed_cond = conds.get(corr.get("proposed_condition_id")) or {}
        accepted_cond = conds.get(s.get("condition_id")) or {}
        rows.append({
            "ts": ts,
            "project": project_id,
            "sheet": s.get("sheet_id"),
            "shape_id": sid,
            "shape_gid": s.get("gid"),
            "actor": actor,
            "session_id": session_id,
            "row_type": "binder_correction",
            "capture_version": 4,
            "origin_method": origin.get("method", "room_binder_v1"),
            "room_number": origin.get("room_number"),
            "room_id": origin.get("room_id"),
            "proposed_verts_norm": corr.get("proposed_verts_norm") or [],
            "accepted_verts_norm": s.get("verts_norm") or [],
            "proposed_condition_id": corr.get("proposed_condition_id"),
            "proposed_finish_tag": proposed_cond.get("finish_tag") or "",
            "accepted_finish_tag": accepted_cond.get("finish_tag") or "",
            "geometry_moved": bool(corr.get("geometry_moved")),
            "reassigned": bool(corr.get("reassigned")),
            "accepted_ts": corr.get("accepted_ts"),
            "measure_role": s.get("measure_role", "floor_area"),
            "computed": s.get("computed") or {},
        })
        updates[key] = fp
    return rows, updates


# ── ai_proposal row family (capture v4) ───────────────────────────────────────
# Every machine proposal the canvas surfaces becomes an explicit lifecycle
# record: shown → accepted | accepted_with_correction | rejected. Kinds:
# room_binder (Propose-rooms shapes, pending until Accept), one_click (accepted
# at the Create gate, corrections graded against the frozen ring afterwards),
# scale_read (the title-block AI suggestion). Hash-gated the corr:{sid} way —
# prop:{gid}:{lifecycle} (delta-content hashes for corrections, so a
# drag→settle→autosave banks once per distinct correction) and
# scale:{sheet}:{shown_ts}:{resolution} — a steady-state autosave appends
# nothing. Rows are dollar-free like everything else here.

_METHOD_KIND = {"room_binder_v1": "room_binder", "one_click_v1": "one_click",
                "mcp_agent_v1": "mcp_agent",   # MCP server propose_takeoff proposals
                "sam2_room_v1": "sam_click"}   # SAM2 mask tier (canvas one-click, flag-gated)


def _proposal_envelope(project_id: str, ts: str, actor: str, session_id: str,
                       kind: str, lifecycle: str) -> dict:
    return {"ts": ts, "project": project_id, "row_type": "ai_proposal",
            "kind": kind, "lifecycle": lifecycle, "capture_version": 4,
            "actor": actor, "session_id": session_id}


def _proposal_rows(project_id: str, ann: dict, state: dict, ts: str, *,
                   actor: str = "", session_id: str = "") -> tuple[list[dict], dict]:
    """AI-proposal lifecycle rows. Sources: shapes whose origin froze what the
    machine proposed (binder shown/accepted, one-click accepted + later
    corrections), the client's rejected_proposals tombstones (pre-review
    deletes/discards — deleting a REVIEWED AI shape is an ordinary takeoff
    change and never lands here), and the client's scale_reads entries.
    Returns (rows, state_updates)."""
    conds = {c.get("id"): c for c in (ann.get("conditions") or []) if c.get("id")}
    rows: list[dict] = []
    updates: dict = {}

    def tag_of(cid):
        return (conds.get(cid) or {}).get("finish_tag") or ""

    def gated(key, fp):
        """True when this (key, fp) already banked; else records it."""
        if state.get(key) == fp or updates.get(key) == fp:
            return True
        updates[key] = fp
        return False

    # ── canvas shapes: binder shown/accepted, one-click accepted+corrections ──
    for s in (ann.get("shapes") or []):
        origin = s.get("origin") or {}
        if origin.get("agent_correction"):
            continue  # Delegated edits are journaled separately, never human-review examples.
        kind = _METHOD_KIND.get(origin.get("method"))
        if not kind or not isinstance(origin.get("proposed_verts_norm"), list):
            continue   # human shape, or a pre-v4 AI shape with nothing frozen to grade
        sid = s.get("id")
        gid = s.get("gid") or sid   # gate falls back to the shape id for gid-less payloads
        if not gid:
            continue
        base = {
            "sheet": s.get("sheet_id"), "shape_id": sid, "shape_gid": s.get("gid"),
            "origin_method": origin.get("method"),
            "origin_via": origin.get("via") or "",   # provenance rider (one-click "voice_deixis")

            "proposed_verts_norm": origin.get("proposed_verts_norm") or [],
            "proposed_condition_id": origin.get("proposed_condition_id"),
            "proposed_finish_tag": tag_of(origin.get("proposed_condition_id")),
            "proposed_ts": origin.get("proposed_ts"),
            "measure_role": s.get("measure_role", "floor_area"),
        }
        if kind == "room_binder":
            base["room_number"] = origin.get("room_number")
            base["room_id"] = origin.get("room_id")
        if origin.get("reviewed") is False:
            # pending proposal on screen — bank "shown" once, verdict comes later
            if not gated(f"prop:{gid}:shown", 1):
                rows.append({**_proposal_envelope(project_id, ts, actor, session_id, kind, "shown"),
                             **base, "computed": s.get("computed") or {}})
            continue
        corr = origin.get("correction") if isinstance(origin.get("correction"), dict) else None
        accepted_ts = origin.get("accepted_ts") or (corr or {}).get("accepted_ts")
        accepted = {
            "accepted_verts_norm": s.get("verts_norm") or [],
            "accepted_condition_id": s.get("condition_id"),
            "accepted_finish_tag": tag_of(s.get("condition_id")),
            "accepted_ts": accepted_ts,
            "latency_ms": _latency_ms(origin.get("proposed_ts"), accepted_ts),
            "computed": s.get("computed") or {},
        }
        if kind == "room_binder":
            # verdict frozen at Accept: clean, or the correction stamped on origin
            if corr:
                if not gated(f"prop:{gid}:accepted_with_correction", _content_fp(corr)):
                    rows.append({**_proposal_envelope(project_id, ts, actor, session_id, kind, "accepted_with_correction"),
                                 **base, **accepted,
                                 "proposed_verts_norm": corr.get("proposed_verts_norm") or base["proposed_verts_norm"],
                                 "proposed_condition_id": corr.get("proposed_condition_id"),
                                 "proposed_finish_tag": tag_of(corr.get("proposed_condition_id")),
                                 "geometry_moved": bool(corr.get("geometry_moved")),
                                 "reassigned": bool(corr.get("reassigned"))})
            elif not gated(f"prop:{gid}:accepted", 1):
                rows.append({**_proposal_envelope(project_id, ts, actor, session_id, kind, "accepted"),
                             **base, **accepted})
        else:   # one_click — reviewed at Create; later edits grade as corrections
            if not gated(f"prop:{gid}:accepted", 1):
                rows.append({**_proposal_envelope(project_id, ts, actor, session_id, kind, "accepted"),
                             **base, **accepted})
            geometry_moved = (s.get("verts_norm") or []) != (origin.get("proposed_verts_norm") or [])
            reassigned = bool(origin.get("proposed_condition_id")) \
                and s.get("condition_id") != origin.get("proposed_condition_id")
            if geometry_moved or reassigned:
                delta = {"accepted_verts_norm": s.get("verts_norm") or [],
                         "accepted_condition_id": s.get("condition_id"),
                         "geometry_moved": geometry_moved, "reassigned": reassigned}
                if not gated(f"prop:{gid}:accepted_with_correction", _content_fp(delta)):
                    rows.append({**_proposal_envelope(project_id, ts, actor, session_id, kind, "accepted_with_correction"),
                                 **base, **accepted,
                                 "geometry_moved": geometry_moved, "reassigned": reassigned})

    # ── rejection tombstones — pre-review deletes/discards the client banked ──
    for t in (ann.get("rejected_proposals") or []):
        if not isinstance(t, dict):
            continue
        origin = t.get("origin") if isinstance(t.get("origin"), dict) else {}
        method = origin.get("method") or ""
        kind = t.get("kind") or _METHOD_KIND.get(method) or method or "unknown"
        fp = _content_fp(t)
        # a pre-Create discard has no shape yet (gid null) — the tombstone's own
        # content hash is its identity, so riding every autosave stays banked-once
        if gated(f"prop:{t.get('gid') or fp}:rejected", fp):
            continue
        rows.append({**_proposal_envelope(project_id, ts, actor, session_id, kind, "rejected"),
                     "sheet": t.get("sheet_id"), "shape_id": t.get("shape_id"),
                     "shape_gid": t.get("gid"),
                     "origin_method": method or None,
                     "proposed_verts_norm": origin.get("proposed_verts_norm") or [],
                     "proposed_condition_id": origin.get("proposed_condition_id"),
                     "proposed_finish_tag": tag_of(origin.get("proposed_condition_id")),
                     "proposed_ts": origin.get("proposed_ts"),
                     "seed_norm": origin.get("seed_norm"),
                     "room_number": origin.get("room_number"),
                     "room_id": origin.get("room_id"),
                     "reject_mode": t.get("reject_mode"),
                     "rejected_ts": t.get("rejected_ts")})

    # ── scale reads — one row per lifecycle transition; never-resolved stays
    # pending (no row beyond "shown") ─────────────────────────────────────────
    for e in (ann.get("scale_reads") or []):
        if not isinstance(e, dict):
            continue
        sheet, shown_ts = e.get("sheet_id"), e.get("shown_ts")
        if not sheet or not shown_ts:
            continue
        res = e.get("resolution") or "pending"
        # "overridden" = the estimator set the scale by hand while the AI
        # suggestion was pending — the proposal lost, so lifecycle "rejected"
        # (resolution + chosen_* carry what won and how).
        lifecycle = {"pending": "shown", "accepted": "accepted"}.get(res, "rejected")
        if gated(f"scale:{sheet}:{shown_ts}:{res}", 1):
            continue
        rows.append({**_proposal_envelope(project_id, ts, actor, session_id, "scale_read", lifecycle),
                     "sheet": sheet,
                     "proposed_label": e.get("proposed_label"),
                     "proposed_upp": e.get("proposed_upp"),
                     "shown_ts": shown_ts,
                     "resolution": res,
                     "resolved_ts": e.get("resolved_ts"),
                     "chosen_label": e.get("chosen_label"),
                     "chosen_upp": e.get("chosen_upp"),
                     "chosen_method": e.get("chosen_method")})
    return rows, updates


from collab.workspace import synchronized

@synchronized("takeoff_capture")
def capture(project_id: str, model: Any, ann: dict, *, commit_seq: Optional[int] = None,
            actor: str = "") -> int:
    """Append one label row per drawn region to the project's takeoff corpus.

    `ann` is the raw canvas annotations (per-region geometry + conditions + scale);
    `model` is the worksheet AFTER run_takeoff (so the assembly is exploded).
    Returns the number of rows written.
    """
    conds = {c.get("id"): c for c in (ann.get("conditions") or []) if c.get("id")}
    upp_by_sheet = {s.get("sheet_id"): (uniform_upp(s) or None) for s in (ann.get("sheets") or [])}

    # derived supporting-materials assembly (quantities only), grouped by finish tag
    asm_by_tag: dict[str, list[dict]] = {}
    for ln in (getattr(model, "estimate_lines", None) or []):
        tag = getattr(ln, "finish_tag", "") or ""
        asm_by_tag.setdefault(tag, []).append({
            "item": getattr(ln, "item", ""),
            "role": getattr(ln, "role", ""),
            "unit": getattr(ln, "unit", ""),
            # measured → finished, dollar-free (the estimator's waste/overage judgment
            # the app already computes): base_qty is pre-waste measured; qty is the
            # finished/ordered amount after waste + coverage rounding. The delta is the
            # learnable signal, dense on every bid — later graded vs the real bid sheet.
            "base_qty": getattr(ln, "base_qty", None),
            "waste_pct": getattr(ln, "waste_pct", 0.0),
            "coverage": getattr(ln, "coverage", None),
            "qty": getattr(ln, "qty", None),
        })

    ts = datetime.now(timezone.utc).isoformat()
    session_id = _session_id(ann)
    rows: list[dict] = []
    seen_fp: dict[str, str] = {}
    meta_updates: dict = {}
    for s in (ann.get("shapes") or []):
        cond = conds.get(s.get("condition_id"))
        if not cond:
            continue  # an orphaned shape (no condition) carries no label
        row = _label_row(project_id, s, cond, upp_by_sheet, ts, actor=actor, session_id=session_id)
        row["commit_seq"] = commit_seq
        row["origin_event"] = "commit"
        row["assembly"] = asm_by_tag.get(row["finish_tag"], [])  # derived supporting materials (qty only; future: explicit per-condition buildup slots in here)
        rows.append(row)
        if s.get("id"):
            seen_fp[s["id"]] = _fingerprint(s, cond)
            m = _shape_meta(s)
            if m:
                meta_updates[f"meta:{s['id']}"] = m

    state = _read_state(project_id)
    corr_rows, corr_updates = _correction_rows(project_id, ann, state, ts,
                                               actor=actor, session_id=session_id)
    rows.extend(corr_rows)
    prop_rows, prop_updates = _proposal_rows(project_id, ann, state, ts,
                                             actor=actor, session_id=session_id)
    rows.extend(prop_rows)
    if not rows:
        return 0
    path = _labels_path(project_id)
    path.parent.mkdir(parents=True, exist_ok=True)
    from collab import workspace
    if workspace.enabled(): workspace.append_events(path,rows)
    else:
        from collab import workspace
        if workspace.enabled(): workspace.append_events(path,rows)
        else:
            with path.open("a") as f:
                for r in rows:
                    f.write(json.dumps(r) + "\n")
    # fold the certified shapes into the autosave state, so the next debounced
    # save doesn't re-bank identical geometry as provisional rows
    state.update(seen_fp)
    state.update(meta_updates)
    state.update(corr_updates)
    state.update(prop_updates)
    _write_state(project_id, state)
    try:
        _mirror(project_id)
    except Exception:  # durability mirror is best-effort, like capture itself
        pass
    try:
        _mirror_job(project_id)
    except Exception:
        pass
    return len(rows)


@synchronized("takeoff_capture")
def capture_autosave(project_id: str, ann: dict, *, actor: str = "") -> int:
    """Provisional capture riding the debounced autosave PUT — a drawn takeoff
    is banked even if the session never reaches commit. Hash-gated per shape:
    a steady-state autosave appends nothing; a vanished (or de-labeled) shape
    leaves a deletion record. Rows are reviewed=False drafts with no assembly —
    the commit path writes the certified, assembly-enriched record.
    Returns the number of events appended."""
    conds = {c.get("id"): c for c in (ann.get("conditions") or []) if c.get("id")}
    upp_by_sheet = {s.get("sheet_id"): (uniform_upp(s) or None) for s in (ann.get("sheets") or [])}
    state = _read_state(project_id)
    ts = datetime.now(timezone.utc).isoformat()
    session_id = _session_id(ann)
    seen: dict[str, str] = {}
    meta: dict[str, dict] = {}
    rows: list[dict] = []
    for s in (ann.get("shapes") or []):
        cond = conds.get(s.get("condition_id"))
        sid = s.get("id")
        if not sid:
            continue
        m = _shape_meta(s)   # remembered even for unlabeled shapes — a de-labeled
        if m:                # shape's deletion record still wants the freshest gid
            meta[sid] = m
        if not cond:
            continue  # unlabeled/anonymous shapes carry no training signal
        fp = _fingerprint(s, cond)
        seen[sid] = fp
        if state.get(sid) == fp:
            continue
        row = _label_row(project_id, s, cond, upp_by_sheet, ts, actor=actor, session_id=session_id)
        row["commit_seq"] = None
        row["origin_event"] = "autosave"
        row["reviewed"] = False   # provisional until the commit gate certifies
        row["assembly"] = []      # exploded only at commit
        rows.append(row)
    # binder corrections + ai_proposal lifecycle rows ride the same save
    # (Accept/Create/reject all trigger an autosave)
    corr_rows, corr_updates = _correction_rows(project_id, ann, state, ts,
                                               actor=actor, session_id=session_id)
    rows.extend(corr_rows)
    prop_rows, prop_updates = _proposal_rows(project_id, ann, state, ts,
                                             actor=actor, session_id=session_id)
    rows.extend(prop_rows)
    for sid in state:
        if sid.startswith(_GATE_PREFIXES):
            continue  # gate/meta keys, not shapes — never a deletion record
        if sid not in seen:
            m = meta.get(sid) or state.get(f"meta:{sid}") or {}
            rows.append({"ts": ts, "project": project_id, "shape_id": sid,
                         "shape_gid": m.get("gid"), "origin_method": m.get("origin_method"),
                         "actor": actor, "session_id": session_id,
                         "origin_event": "autosave_delete", "deleted": True,
                         "reviewed": False, "capture_version": 4})
    if rows:
        path = _labels_path(project_id)
        path.parent.mkdir(parents=True, exist_ok=True)
        from collab import workspace
        if workspace.enabled(): workspace.append_events(path,rows)
        else:
            with path.open("a") as f:
                for r in rows:
                    f.write(json.dumps(r) + "\n")
        try:
            _mirror(project_id)
        except Exception:
            pass
        try:
            _mirror_job(project_id)
        except Exception:
            pass
    # the new state = live shape fingerprints + correction gates and meta for
    # shapes still present (a deleted shape's correction is already banked).
    # prop:/scale: gates persist unconditionally — a rejection tombstone rides
    # every autosave after its shape is gone and must stay banked-once.
    next_state = dict(seen)
    for k, v in {**{k: v for k, v in state.items() if k.startswith("corr:")}, **corr_updates}.items():
        if k[len("corr:"):] in seen:
            next_state[k] = v
    for sid, m in meta.items():
        if sid in seen:
            next_state[f"meta:{sid}"] = m
    for k, v in state.items():
        if k.startswith(("prop:", "scale:")):
            next_state[k] = v
    next_state.update(prop_updates)
    if rows or next_state != state:
        _write_state(project_id, next_state)
    return len(rows)


def summary(project_id: str) -> dict:
    """Counts for verifying the corpus is growing. `rows` = total events
    appended (the trajectory); `regions` = distinct live shapes (deletions
    drop out); `certified_rows`/`provisional_rows` split the two capture
    tiers so the growth counter shows ink vs pencil."""
    path = _labels_path(project_id)
    from collab import workspace
    if not workspace.enabled() and not path.exists():
        return {"rows": 0, "regions": 0, "commits": 0,
                "certified_rows": 0, "provisional_rows": 0,
                "correction_rows": 0, "proposal_rows": 0, "last_ts": None}
    lines = [json.dumps(row) for row in workspace.events(path)] if workspace.enabled() else [l for l in path.read_text().splitlines() if l.strip()]
    shapes: dict[str, dict] = {}
    commits: set = set()
    certified = provisional = corrections = proposals = 0
    last_ts = None
    for l in lines:
        try:
            r = json.loads(l)
        except ValueError:
            continue
        if r.get("row_type") == "ai_proposal":
            proposals += 1            # lifecycle rows, not label rows — own tally
            last_ts = r.get("ts") or last_ts
            continue
        if r.get("row_type") == "binder_correction":
            corrections += 1          # delta rows, not label rows — own tally
            last_ts = r.get("ts") or last_ts
            continue
        sid = r.get("shape_id")
        if r.get("deleted"):
            shapes.pop(sid, None)
        elif sid:
            shapes[sid] = r
            if r.get("reviewed"):
                certified += 1
            else:
                provisional += 1
        if r.get("commit_seq") is not None:
            commits.add(r.get("commit_seq"))
        last_ts = r.get("ts") or last_ts
    out = {"rows": len(lines), "regions": len(shapes), "commits": len(commits),
           "certified_rows": certified, "provisional_rows": provisional,
           "correction_rows": corrections, "proposal_rows": proposals, "last_ts": last_ts}
    jm = resolve_job_dir_bounded(store.get_project(project_id) or {})
    if jm is not None:
        out["job_mirror"] = jm
    return out
