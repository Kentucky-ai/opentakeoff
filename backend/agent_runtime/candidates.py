"""Immutable geometry handles; the model selects IDs, never rewrites detected vertices."""
from __future__ import annotations

import copy
from datetime import datetime, timedelta, timezone
from functools import lru_cache
import hashlib
import math
from pathlib import Path
import secrets

from fastapi import HTTPException

import sheet_image
import store
from canvas_export import _parse_key
from agent_runtime.receipts import digest
from agent_runtime.calibration import context as calibration_context

KEY = "_agent_candidates"
MAX_CANDIDATES = 10000
TTL_SECONDS = 3600


@lru_cache(maxsize=128)
def _source_hash(path: str, identity: tuple) -> str:
    h = hashlib.sha256()
    with Path(path).open("rb") as file:
        for chunk in iter(lambda: file.read(1024 * 1024), b""):
            h.update(chunk)
    if _identity(Path(path)) != identity:
        raise HTTPException(409, "source changed while being read; retry the analysis")
    return h.hexdigest()


def _identity(path: Path) -> tuple:
    stat = path.stat()
    return stat.st_dev, stat.st_ino, stat.st_size, stat.st_mtime_ns, stat.st_ctime_ns


def snapshot(project_id: str, sheet: str, ann: dict) -> dict:
    # a sheets[] entry with no sheet_id (an API client's PUT) is no sheet: never a KeyError (500) here (audit B64)
    rec = next((s for s in ann.get("sheets") or [] if isinstance(s, dict) and isinstance(s.get("sheet_id"), str)
                and _parse_key(s["sheet_id"]) == _parse_key(sheet)), None)
    if rec is None:
        raise HTTPException(422, "open this source sheet on the canvas before requesting candidate IDs")
    name, page = _parse_key(sheet)
    root = (store.PROJECTS_DIR / project_id / "source").resolve()
    path = (root / name).resolve()
    if path.parent != root:
        raise HTTPException(422, "invalid source sheet")
    try:
        identity = _identity(path)
        source_hash = _source_hash(str(path), identity)
        width, height, rotation = sheet_image.sheet_page_pt(root, sheet)
        if _identity(path) != identity:
            raise HTTPException(409, "source changed during dependency capture; reanalyze")
    except (OSError, IndexError, ValueError) as error:
        raise HTTPException(409, "candidate source unavailable; refresh the source sheet") from error
    project = store.get_project(project_id) or {}
    files = project.get("source_files") or []
    manifest = next((f for f in files if f.get("name") == name), {})
    if manifest.get("superseded_by"):
        raise HTTPException(409, "source has been superseded; use its current revision")
    return {"sheet_id": rec["sheet_id"], "source_hash": source_hash, "page": page,
            "dims": {"w": width * 2, "h": height * 2}, "rotation": rotation,
            "sheet_hash": digest(rec), "manifest_hash": digest(manifest),
            "upp": rec.get("units_per_px") or 0,
            "calibration": calibration_context(rec),
            # the active package only: a package added since (a takeoff's own new Flooring condition adds one to a
            # General project) cannot change where a candidate books, and resolve() checks the booking against the
            # current packages anyway (live 2026-10-29: all 24 rooms of a floor takeoff refused as "changed")
            "work_package_context": digest({"active_work_package_id": project.get("active_work_package_id")})}


def capture(project_id: str, ann: dict, sheet_ids: list[str] | None = None, limit: int = 200) -> dict:
    # Capture dependencies BEFORE the engine runs; checking only after it runs
    # would bless old geometry with a new source hash.
    out = {}
    wanted = {_parse_key(key) for key in sheet_ids} if sheet_ids is not None else None
    for rec in ann.get("sheets", []):
        key = rec["sheet_id"]
        if wanted is not None and _parse_key(key) not in wanted:
            continue
        if len(out) >= limit:
            break
        try:
            out[key] = snapshot(project_id, key, ann)
        except HTTPException:
            continue
    return out


def _public(record: dict) -> dict:
    keys = ("candidate_id", "kind", "sheet_id", "label", "measure_role", "expires_at", "vertex_count",
            "preview", "warnings", "evidence", "submitted", "shape_id", "condition_id", "repair", "linear_repair", "measurement_frame")
    out = {k: copy.deepcopy(record[k]) for k in keys if k in record}
    if record.get("measure_role") == "count" and len(record.get("geometry") or []) == 1:
        # Two immutable numbers let a paged count audit compare placements
        # without one detail/image call per marker. Selection still uses IDs;
        # this read never grants authority to replace server geometry.
        out["point_norm"] = copy.deepcopy(record["geometry"][0])
        if record.get("kind") == "symbol_sweep":
            out.setdefault("evidence", {}).setdefault("placement",
                "seed_instance" if record.get("label") == "seed instance" else "matched_instance")
    return out


def _visible(record, project_id: str, scope: str) -> bool:
    return bool(record) and record.get("project_id") == project_id and record["owner"] == scope


def _one_edit(a: str, b: str) -> bool:
    """True when ``b`` is ``a`` with one character dropped, added or changed."""
    if a == b or abs(len(a) - len(b)) > 1:
        return False
    if len(a) == len(b):
        return sum(x != y for x, y in zip(a, b)) == 1
    short, long_ = (a, b) if len(a) < len(b) else (b, a)
    i = next((k for k, (x, y) in enumerate(zip(short, long_)) if x != y), len(short))
    return short[i:] == long_[i + 1:]


def _why_missing(project_id: str, ann: dict, candidate_id, scope: str) -> str:
    """What a model can do about one ID it cannot see (eval 2026-10-21: one mistyped character
    refused seven whole propose_candidates batches, and the 404 never said which ID). Only IDs the
    caller sent, or IDs already in its own project and owner scope, are ever named."""
    text = str(candidate_id)
    if text.startswith("shp"):
        return (f"{text} is a canvas shape ID, not a candidate; candidate IDs start cand_. Read shapes with "
                "get_annotations and change a pending one with revise_proposal (combine_candidates also takes shape IDs)")
    near = [key for key, record in ann.get(KEY, {}).items()
            if _visible(record, project_id, scope) and _one_edit(text, key)]
    return f"{text} (did you mean {near[0]}?)" if len(near) == 1 else text


def require_visible(project_id: str, ann: dict, ids, scope: str) -> None:
    """Refuse a batch naming EVERY ID it cannot see, so a retry drops only those."""
    records = ann.get(KEY, {})
    missing = [i for i in dict.fromkeys(ids) if not _visible(records.get(i), project_id, scope)]
    if not missing:
        return
    why = "; ".join(_why_missing(project_id, ann, i, scope) for i in missing)
    if len(missing) == 1 and len(ids) == 1:
        raise HTTPException(404, f"candidate {why} not visible in this project and actor scope")
    raise HTTPException(404, f"{len(missing)} of {len(list(dict.fromkeys(ids)))} candidate IDs not visible in this project "
                             f"and actor scope: {why}. Nothing was done; retry without those IDs")


def fetch(project_id: str, ann: dict, candidate_id: str, scope: str, *, fresh: bool = True) -> dict:
    record = ann.get(KEY, {}).get(candidate_id)
    if not _visible(record, project_id, scope):
        require_visible(project_id, ann, [candidate_id], scope)
    if fresh:
        if record["expires_at"] <= datetime.now(timezone.utc).isoformat():
            raise HTTPException(409, "candidate expired; run the analysis again")
        if snapshot(project_id, record["sheet_id"], ann) != record["dependencies"]:
            raise HTTPException(409, "candidate source, calibration or sheet settings changed; run the analysis again")
    return record


def public(project_id: str, ann: dict, candidate_id: str, scope: str) -> dict:
    return _public(fetch(project_id, ann, candidate_id, scope))


def _geometry(verts, role: str) -> list:
    need = 1 if role == "count" else 3 if role == "floor_area" else 2
    if not isinstance(verts, list) or not need <= len(verts) <= 10000:
        raise HTTPException(422, "candidate has invalid geometry cardinality")
    if role == "count" and len(verts) != 1:
        raise HTTPException(422, "a count candidate must have one point")
    for point in verts:
        if not isinstance(point, (list, tuple)) or len(point) != 2 or any(
                isinstance(c, bool) or not isinstance(c, (int, float)) or not math.isfinite(c) or not 0 <= c <= 1 for c in point):
            raise HTTPException(422, "candidate vertices must be finite page fractions")
    if role == "floor_area":
        from shapely.geometry import Polygon
        polygon = Polygon(verts)
        if not polygon.is_valid or polygon.area <= 0:
            raise HTTPException(422, "candidate polygon is not simple and nonzero")
    clean = [list(p) for p in verts]
    if role == "linear":
        # Guided paths can repeat their starting endpoint. Preserve every
        # nonzero segment and bend; duplicate vertices are not extra wall legs.
        clean = [point for index, point in enumerate(clean) if index == 0 or point != clean[index - 1]]
        if len(clean) < 2:
            raise HTTPException(422, "candidate linear geometry has zero length")
    return clean


def _holes(exterior: list, rings) -> list:
    """Validated cutout rings for a floor_area candidate: each a valid ring inside the exterior, together a valid polygon."""
    from shapely.geometry import Polygon
    if not isinstance(rings, list) or not 1 <= len(rings) <= 200:
        raise HTTPException(422, "candidate holes have invalid cardinality")
    out = []
    for ring in rings:
        if isinstance(ring, list) and len(ring) > 3 and ring[0] == ring[-1]:
            ring = ring[:-1]
        out.append(_geometry(ring, "floor_area"))
    polygon = Polygon(exterior, out)
    if not polygon.is_valid or polygon.area <= 0:
        raise HTTPException(422, "candidate polygon with holes is not valid")
    return out



HOLE_KINDS = {"floor_model", "floor_model_click", "combine_candidates", "shape"}     # analyses whose rooms may carry cutouts (the canvas computes holes; geometry.js #140)



def register(project_id: str, ann: dict, output: dict, tool: str, scope: str, before: dict, metrics) -> dict:
    out = copy.deepcopy(output)
    records = ann.setdefault(KEY, {})
    analysis_id = "analysis_" + secrets.token_urlsafe(16)
    issued = []
    rows_by_id = {}
    now = datetime.now(timezone.utc)
    # Expired unsubmitted analyses have no durable effect to preserve.
    for key in list(records):
        if not records[key]["submitted"] and records[key]["expires_at"] <= now.isoformat():
            del records[key]

    def add(row: dict, sheet: str, verts, role: str, label: str = "", symbol_box=None):
        allows_cutouts = tool in HOLE_KINDS or (tool == "trace_room" and out.get("engine") == "it33b")
        holes = row.get("holes_norm") if allows_cutouts else None
        if (any(row.get(k) for k in ("holes_norm", "verts_norm_holes", "islands"))
                and not (holes and role == "floor_area" and not row.get("verts_norm_holes") and not row.get("islands"))):
            row["withheld_reason"] = "geometry has islands/holes unsupported by this proposal contract"
            return
        try:
            dependencies = snapshot(project_id, sheet, ann)
        except HTTPException as error:
            if error.status_code != 422:
                raise
            row["withheld_reason"] = str(error.detail)
            if str(error.detail).startswith('open this source sheet'):
                out.update(partial=True)
                out.setdefault('reason','sheet_not_registered')
                out.setdefault('message','Open the source sheet on the canvas and wait until it is saved. Counts require source registration, not a scale.')
            return
        if dependencies["sheet_id"] not in before:
            row["withheld_reason"] = "dependencies outside this analysis capture; constrain explicit sheet_ids and retry"
            return
        if before[dependencies["sheet_id"]] != dependencies:
            raise HTTPException(409, "source or calibration changed during analysis; run it again")
        if len(records) >= MAX_CANDIDATES:
            raise HTTPException(409, "candidate capacity reached; no analysis artifacts saved")
        try:
            clean = _geometry(verts, role)
            clean_holes = _holes(clean, holes) if holes else None
        except HTTPException as error:
            if error.status_code != 422:
                raise
            row["withheld_reason"] = str(error.detail)
            out["partial"] = True
            out.setdefault("reason", "invalid_geometry")
            coverage = out.setdefault("coverage", {})
            coverage.update(complete=False, absence_claimed=False)
            return
        from agent_runtime.calibration import frame, require_supported
        measurement = None
        if role != "count":
            try:
                shape = {"measure_role":role,"verts_norm":clean,
                    **({"verts_norm_holes":clean_holes} if clean_holes else {})}
                resolved = require_supported(dependencies,role,shape=shape)
                # Keep the existing unscaled uniform-sheet inspection workflow;
                # it has no physical preview and still cannot be proposed.
                if resolved or dependencies["upp"]:
                    measurement = frame(dependencies,shape)
                if out.get("calibration_region_id") and (measurement or {}).get("region_id") != out["calibration_region_id"]:
                    raise HTTPException(422,"Detected geometry lies outside the selected calibration region")
            except HTTPException as error:
                row["withheld_reason"] = str(error.detail)
                out.update(partial=True)
                out.setdefault("coverage",{}).update(complete=False,absence_claimed=False)
                return
        candidate_id = "cand_" + secrets.token_urlsafe(16)
        preview = {k: row[k] for k in ("area_sf", "perimeter_lf", "length_ft", "confidence", "score") if row.get(k) is not None}
        if role == "count":
            preview["count"] = 1
        warnings = [] if measurement or role == "count" else ["sheet is uncalibrated; calibrate and reanalyze before proposing"]
        if row.get("note") or out.get("note"):
            warnings.append(str(row.get("note") or out["note"])[:600])
        record = {"candidate_id": candidate_id, "analysis_id": analysis_id, "project_id": project_id, "owner": scope, "kind": tool, "sheet_id": dependencies["sheet_id"],
                  "label": label, "measure_role": role, "geometry": clean, "dependencies": dependencies,
                  "expires_at": (now + timedelta(seconds=TTL_SECONDS)).isoformat(), "submitted": False,
                  "vertex_count": len(clean), "preview": preview, "warnings": warnings,
                  "evidence": {"sheet_id": dependencies["sheet_id"], "source_hash": dependencies["source_hash"], "method": tool,
                               **({"engine": out["engine"]} if out.get("engine") else {})},
                  "raster_traced": bool(row.get("raster_traced"))}
        if clean_holes:
            record["holes"] = clean_holes
        if measurement:
            record["measurement_frame"] = measurement
            record["warnings"] = [w for w in record["warnings"] if not w.startswith("sheet is uncalibrated")]
        records[candidate_id] = record
        if tool == 'symbol_sweep':
            record['evidence']['marker_note'] = 'Count marker at the symbol linework centroid; it represents the whole symbol, not a separate point fixture.'
            record['evidence']['placement'] = 'seed_instance' if label == 'seed instance' else 'matched_instance'
            if isinstance(row.get('symbol_label'), str) and row['symbol_label']:
                record['evidence']['symbol_label'] = row['symbol_label']
            if (isinstance(symbol_box,list) and len(symbol_box)==4
                and all(type(n) in (int,float) and math.isfinite(n) and 0<=n<=1 for n in symbol_box)
                and symbol_box[0]<symbol_box[2] and symbol_box[1]<symbol_box[3]):
                record['evidence']['symbol_bounds_norm'] = list(symbol_box)
        issued.append(candidate_id)
        rows_by_id[candidate_id] = row
        row.update(candidate_id=candidate_id, vertex_count=len(clean), warnings=warnings)

    if tool == "trace_room" and out.get("status") == "ok":
        add(out, out["sheet"], out.get("verts_norm"), "floor_area")
    elif tool in ("detect_rooms", "floor_model", "floor_model_click", "combine_candidates", "shape"):
        for row in out.get("rooms", []):
            add(row, out["sheet"], row.get("verts_norm"), "floor_area", str(row.get("room") or ""))
        if tool == "combine_candidates":
            for row in out.get("runs", []):
                add(row, out["sheet"], row.get("points_norm"), "linear", str(row.get("label") or ""))
    elif tool == "trace_line":
        if out.get('guided_requested'):
            guided=out.get('reading_proposal') or {}
            if guided.get('guided') is True and guided.get('proposal') is True and guided.get('points_norm'):
                add(guided,out.get('sheet_id') or out.get('sheet'),guided['points_norm'],'linear')
                if guided.get('candidate_id'):
                    out['guided_candidate']=guided
                    record=records[guided['candidate_id']]
                    record['evidence']['marker_note']='Source-traced guided run; the separate primary trace is not the requested bounded scope.'
                    if guided.get('engine'):
                        record['evidence']['engine']=guided['engine']
            if not out.get('guided_candidate'):
                out.update(partial=True,reason='guided_trace_unavailable')
                out.setdefault('coverage',{}).update(complete=False,absence_claimed=False)
                out['next']='Requested line bounds were not satisfied. Inspect declined picks or change the source-backed picks; the primary run is not an eligible replacement.'
        elif out.get('points_norm'):
            add(out, out.get("sheet_id") or out.get("sheet"), out["points_norm"], "linear")
    elif tool == "measure_systems":
        for row in out.get("runs", []):
            add(row, out["sheet"], row.get("points_norm"), "linear", str(row.get("label") or ""))
    elif tool in ("hvac_model", "sprinkler_model"):    # HVAC / Fire Suppression runs (linear) and counted markers (one point each)
        for row in out.get("runs", []):
            add(row, out["sheet"], row.get("points_norm"), "linear", str(row.get("label") or ""))
        for row in out.get("markers", []):
            add(row, out["sheet"], [row["center_norm"]], "count", str(row.get("label") or ""))
    elif tool == "symbol_sweep":
        for row in out.get("sheets", []):
            if row.get("source") and not out["seed"].get("thin"):
                add(out["seed"], row["sheet_id"], [out["seed"]["center_norm"]], "count", "seed instance",out['seed'].get('rect_norm'))
            for match in row.get("matches", []):
                if out["seed"].get("thin"):
                    match["withheld_reason"] = "thin seed is not a complete symbol"
                else:
                    add(match, row["sheet_id"], [match["at_norm"]], "count", match.get('symbol_label') or '')
    # Preview uses the same quantity computer as submission and the canvas.
    # Engine scores remain evidence; engine arithmetic never replaces it.
    measurable = [records[key] for key in issued if records[key].get("measurement_frame") or records[key]["measure_role"] == "count"]
    if measurable:
        inputs = [{"shape": {"measure_role": r["measure_role"], "verts_norm": r["geometry"], **({"verts_norm_holes":r["holes"]} if r.get("holes") else {})}, "dependencies": r["dependencies"]} for r in measurable]
        values = metrics(inputs, {})
        if len(values) != len(measurable):
            raise HTTPException(503, "preview verification did not cover every candidate")
        for record, value in zip(measurable, values):
            record["preview"].update(value)
            row = rows_by_id[record["candidate_id"]]
            row.update(value)
            if record["measure_role"] == "linear":
                record["preview"]["length_ft"] = row["length_ft"] = value["perimeter_lf"]
    for key in issued:
        if not records[key].get("measurement_frame") and records[key]["measure_role"] != "count":
            for field in ("area_sf", "perimeter_lf", "length_ft"):
                records[key]["preview"].pop(field, None)
                rows_by_id[key].pop(field, None)
    # Keep coverage, quantities and ambiguity disclosures, remove geometry.
    def compact(value):
        if isinstance(value, list):
            return [compact(v) for v in value]
        if isinstance(value, dict):
            return {k: compact(v) for k, v in value.items() if k not in (
                "verts_norm", "points_norm", "points", "vertices", "holes_norm", "open_edges", "center_norm", "rect_norm")}
        return value
    out = compact(out)
    if tool == 'symbol_sweep' and out.get('seed', {}).get('measurement_available') is False:
        # Worker defaults protect ID eligibility internally. They are not
        # measured zeroes or a diagnosis of seed quality for the model.
        out['seed'] = {key: value for key, value in out['seed'].items()
                       if key not in ('thin', 'segments', 'length_px')}
        out['seed']['note'] = 'Seed quality was not determined before analysis stopped.'
    out["candidate_mode"] = True
    out["analysis_id"] = analysis_id
    out["candidate_count"] = len(issued)
    out["candidate_inspection_available"] = bool(issued)
    inspection='Inspect candidate IDs with get_candidate/get_candidate_image; propose selected IDs with propose_candidates and an existing condition_id. Coverage warnings still apply.'
    fallback={
        'combine_candidates':'Inspect the repaired candidates before proposing.',
        'shape':'The shape outline could not be read as a candidate; correct it on the canvas.',
        'floor_model':'Inspect returned room IDs; recover missing rooms with floor_model_click or manual source review.',
        'floor_model_click':'Inspect the selected room or face against the source; measure manually if no valid floor boundary was returned.',
        'detect_rooms':'Narrow the region, then trace_room at each missing room label; draw unresolved rooms manually.',
        'trace_room':'Try a smaller region or another seed; draw this room manually if its boundary stays open.',
        'trace_line':'Trace shorter segments through the intended line; use manual linear drawing for unresolved segments.',
        'hvac_model':'Inspect the returned run and count IDs against the source; draw what the HVAC model missed by hand.',
        'sprinkler_model':'Inspect the returned sprinkler head and pipe IDs against the source; draw what the Fire Suppression model missed by hand.',
        'measure_systems':'Name other networks (list_systems), or one run of a network between two stops; draw an undrawn run manually.',
        'symbol_sweep':'Marquee a complete legend symbol or a user-picked example; count unresolved instances manually.',
    }[tool]
    prior_next=out.get('next')
    if not issued:
        fallback = 'No candidate IDs were issued; do not call list_candidates for this analysis. ' + fallback
        if out.get('reason')=='sheet_not_registered':
            fallback = 'Open the intended source sheet and wait for its canvas save, then reanalyze. Counts do not require calibration. Do not list this empty analysis; finish unresolved work manually if needed.'
        out['partial']=True
        status=out.get('status')
        unscaled=tool!='symbol_sweep' and before and not any(dependency.get('upp') for dependency in before.values())
        out.setdefault('reason','no_scale' if unscaled else
                       'no_vector_geometry' if status=='no_vectors' else
                       'no_closed_boundary' if status in ('escaped','leak') else
                       'region_too_large' if status=='truncated' else 'no_eligible_geometry')
        out.setdefault('message','No eligible geometry was returned. Nothing was proposed.')
        if out['reason']=='no_scale':fallback='Calibrate the sheet or its viewport, then reanalyze. Do not use unscaled quantities. '+fallback
        out.setdefault('coverage',{'complete':False,'analyzed_fraction':None,'absence_claimed':False})
    out['next']=' '.join(part for part in (prior_next,inspection if issued else '',fallback if out.get('partial') else '') if part)
    if tool == 'symbol_sweep' and len(issued) > SWEEP_LISTED:
        return sweep_view(out)
    return out


SWEEP_LISTED = 25      # match locations a symbol sweep lists to the model; the rest are counted by region


def _region(at) -> str:
    """Where on the sheet, in words: a 3 x 3 grid of the page (top-left ... bottom-right)."""
    if not (isinstance(at, (list, tuple)) and len(at) == 2):
        return "unplaced"
    col = ("left", "centre", "right")[min(2, max(0, int(at[0] * 3)))]
    row = ("top", "middle", "bottom")[min(2, max(0, int(at[1] * 3)))]
    return f"{row}-{col}"


def sweep_view(out: dict) -> dict:
    """A symbol sweep for the model, compact (electrical trade check 2026-11-21: a 100-match sweep listed every match, the
    list was cut at the model's result allowance, and the model proposed only the matches it saw, or none). Totals by
    class (sure = issued candidates, to check = withheld) and per sheet come first, then counts by region and at most
    SWEEP_LISTED locations; the analysis_id is the handle that places all of them: propose_symbol_count(handle=...)."""
    sheets, listed = [], 0
    for row in out.get("sheets") or []:
        matches = [m for m in row.get("matches") or [] if m.get("candidate_id")]
        withheld = list(row.get("withheld") or [])
        regions: dict = {}
        for m in matches:
            regions.setdefault(_region(m.get("at_norm")), [0, 0])[0] += 1
        for w in withheld:
            regions.setdefault(_region(w.get("at_norm")), [0, 0])[1] += 1
        take = matches[:max(0, SWEEP_LISTED - listed)]
        listed += len(take)
        sheets.append({"sheet_id": row.get("sheet_id"), "sure": len(matches), "to_check": len(withheld),
                       "by_region": {k: {"sure": v[0], "to_check": v[1]} for k, v in sorted(regions.items())},
                       "locations": [{"candidate_id": m["candidate_id"], "at_norm": m.get("at_norm"),
                                      **({"score": m["score"]} if m.get("score") is not None else {})} for m in take],
                       "locations_not_listed": len(matches) - len(take),
                       "to_check_sample": [{k: w[k] for k in ("index", "at_norm", "reason") if k in w} for w in withheld[:5]],
                       **{k: row[k] for k in ("coverage", "searched", "note", "reason") if k in row}})
    sure = sum(r["sure"] for r in sheets)
    to_check = sum(r["to_check"] for r in sheets)
    handle = out["analysis_id"]
    first = {"summary": {"sure": sure, "to_check": to_check, "sheets": len(sheets), "listed": listed},
             "handle": handle,
             "next": (f"Call propose_symbol_count with handle={handle} and a count condition_id to place all {sure} sure "
                      f"matches as pencil for review. The {to_check} to-check near-matches stay out unless you look at "
                      "them and name them. Locations past the first " + str(SWEEP_LISTED) + " are counted by region, "
                      "not listed: list_candidates with this analysis_id pages through every one.")}
    rest = {k: v for k, v in out.items() if k not in ("sheets", "next")}
    return {**first, "per_sheet": sheets, **rest, "sweep_next": out.get("next")}


def analysis_ids(ann: dict, analysis_id: str, scope: str, project_id: str) -> list[str]:
    """The candidate IDs one analysis issued to this actor, unsubmitted (the handle a sweep's propose places)."""
    return sorted(r["candidate_id"] for r in ann.get(KEY, {}).values()
                  if r["analysis_id"] == analysis_id and r["owner"] == scope and r["project_id"] == project_id
                  and not r["submitted"])


def page(project_id: str, ann: dict, analysis_id: str, scope: str, offset: int, limit: int) -> dict:
    rows = [record for record in ann.get(KEY, {}).values() if record["analysis_id"] == analysis_id
            and record["project_id"] == project_id and record["owner"] == scope]
    if not rows:
        raise HTTPException(404, "candidate analysis not visible or expired; run the analysis again")
    subset = rows[offset:offset + limit]
    result = [public(project_id, ann, row["candidate_id"], scope) for row in subset]
    end = offset + len(subset)
    return {"analysis_id": analysis_id, "candidates": result, "total": len(rows), "offset": offset,
            "has_more": end < len(rows), "next_offset": end if end < len(rows) else None}


def resolve(project_id: str, ann: dict, ids: list[str], condition_id: str, scope: str, metrics,
            suite_packages: frozenset = frozenset()) -> list[dict]:
    """``suite_packages``: package ids a SERVER suite tool books to explicitly (floor_takeoff -> the project's Flooring
    packages, 2026-10-18), beside the active one. With General takeoff active, any selection books to a condition of any
    package (tester 2026-10-23: "the general suite gets access to everything"; 2026-10-29: "General has the ability to do
    anything!"). A specific trade active still books only to its own package."""
    cond = next((c for c in ann.get("conditions", []) if c["id"] == condition_id), None)
    if cond is None:
        raise HTTPException(422, "unknown condition_id; read current conditions first")
    project = store.get_project(project_id) or {}
    active_package = project.get("active_work_package_id")
    if active_package and cond.get("work_package_id") != active_package:
        import project_scope
        active = project_scope.active_package(project) or {}
        theirs_pkg = next((p for p in project.get("work_packages") or [] if isinstance(p, dict) and p.get("id") == cond.get("work_package_id")), {})
        import trade_catalog
        def catch_all(p):
            # General in any spelling, or a trade the catalog doesn't know (a typed one like "Everything"), works across
            # every trade; only a real catalog trade (Drywall, Electrical…) keeps its isolation
            trade = str(p.get("trade") or "").strip().lower()
            label = str(p.get("label") or "").strip().lower()
            return (p.get("id") == "general" or trade in ("", "general") or label.startswith("general")
                    or (trade and trade_catalog.find(trade) is None and trade_catalog.find(p.get("suite_id") or "") is None))
        # live 2026-10-31: a project whose active package was "Everything" (no single trade) refused every General
        # condition (CPT-1, CPT-2, LVT-1) — 28 floor rooms not saved. A catch-all package active books to any package,
        # and a condition filed under General (the shared package) is bookable whichever package is active.
        if not active or catch_all(active) or (theirs_pkg and catch_all(theirs_pkg)) or cond.get("work_package_id") == "general":
            # General takeoff books to a condition of any package (owner 2026-10-21/23: "the general suite gets access
            # to everything"); live 2026-10-29 a General-only project's floor_takeoff made Flooring conditions and every
            # room it measured was refused here, because Flooring was not among the project's enabled packages
            suite_packages = frozenset({*suite_packages, cond.get("work_package_id")})
        elif theirs_pkg:
            # Owner rule 2026-12-04: "nothing should ever result in a failed takeoff with models and the assistant turned
            # on". Every caller of resolve() is the Assistant / a server suite tool (propose_candidates, propose-analysis,
            # floor_takeoff): an Assistant takeoff of trade X books to X's own condition whenever X's package is enabled
            # on the project, whatever package is active (live 1.0.23: Electrical suite open, Flooring still active on
            # the server, every electrical device refused). Human isolation stays on the canvas, which lists only the
            # active package's conditions; a package the project does not enable is still refused below.
            suite_packages = frozenset({*suite_packages, cond.get("work_package_id")})
    if active_package and cond.get("work_package_id") != active_package and cond.get("work_package_id") not in suite_packages:
        # Say which packages and what does work (audit 2026-10-22: "select one in the active package" sent the model to a
        # condition that did not exist, and it retried the same refusal seven times).
        labels = {p.get("id"): p.get("label") or p.get("id") for p in project.get("work_packages") or [] if isinstance(p, dict)}
        theirs, active = labels.get(cond.get("work_package_id"), cond.get("work_package_id")), labels.get(active_package, active_package)
        raise HTTPException(409, f"Condition belongs to a different work package: {cond.get('finish_tag') or condition_id} is "
                                 f"in {theirs}, a package this project does not enable ({active} is active). propose_candidates books to any "
                                 "package the project enables, so do not retry: book to a condition of an enabled package, "
                                 f"or the person adds {theirs} in Manage trades & suites.")
    policies = {"area": {"floor_area"}, "volume": {"floor_area"}, "linear": {"linear"}, "count": {"count"}, "each": {"count"}}
    if cond.get("trade") and cond.get("measure_kind") not in policies:
        raise HTTPException(422, "condition has no supported measurement dimension")
    allowed = policies.get(cond.get("measure_kind")) if cond.get("trade") else {
        "base": {"linear"}, "transition": {"linear"}, "lvt": {"floor_area"}}.get(cond.get("flooring_type"))
    require_visible(project_id, ann, ids, scope)
    shapes = []
    for candidate_id in ids:
        record = fetch(project_id, ann, candidate_id, scope)
        wall = None
        surface_height = None
        role = record["measure_role"]
        if cond.get("trade") == "drywall" and cond.get("drywall"):
            from assisted_walls import proposal
            wall = proposal(project_id, cond, record)
            role = "surface_area"
            surface_height = wall["height_ft"]
        elif cond.get("trade") and cond.get("measure_kind") == "area" and role == "linear":
            # General wall finishes use the same frozen traced run and shared
            # surface ruler. This does not interpret a wall assembly or turn
            # missing/inferred heights into measurements.
            from measurement_metadata import require_surface_parameter
            require_surface_parameter({}, cond, new_proposal=True)
            surface_height = cond.get("height_ft")
            if surface_height is None:
                surface_height = (cond.get("params") or {}).get("height_ft")
            if (isinstance(surface_height, bool) or not isinstance(surface_height, (int, float))
                    or not math.isfinite(surface_height) or surface_height <= 0):
                raise HTTPException(422, "A general wall-surface proposal needs an explicit positive height in feet")
            if len(record["geometry"]) != 2:
                raise HTTPException(422, "General wall-surface candidates require one straight run; review bends separately")
            role = "surface_area"
        from agent_runtime.geometry_diagnostics import measurement_frame
        measurement_frame(record) if record["measure_role"] != "count" else None
        if record["submitted"]:
            raise HTTPException(409, "candidate already submitted; inspect its existing proposal, do not submit it under a new operation ID")
        if allowed is not None and role not in (allowed | ({"surface_area"} if surface_height is not None else set())):
            raise HTTPException(422, "candidate measurement dimension is incompatible with this condition")
        # Rerunning an analysis must not evade duplicate protection by issuing
        # new candidate IDs for the same takeoff on the same condition.
        from shapely.geometry import LineString, Polygon
        # A count or a run is checked once, within tolerance, by the save itself (canvas_dupes in
        # main._append_agent_shapes): a repeat is skipped as already_on_canvas and the rest still land (live
        # 2026-12-04: a second pass refused the whole batch or, a pixel off, doubled every device).
        for existing in ([] if role in ("count", "linear") else list(ann.get("shapes", [])) + [item["shape"] for item in shapes]):
            if (existing.get("condition_id") != condition_id or
                    _parse_key(existing.get("sheet_id", "")) != _parse_key(record["sheet_id"]) or
                    (existing.get("measure_role") or "floor_area") != role):
                continue
            try:
                old, new = existing["verts_norm"], record["geometry"]
                equal = old[:1] == new[:1] if record["measure_role"] == "count" else (
                    Polygon(old, existing.get("verts_norm_holes")).equals(Polygon(new, record.get("holes"))) if record["measure_role"] == "floor_area" else LineString(old).equals(LineString(new)))
            except (KeyError, ValueError, TypeError) as error:
                raise HTTPException(409, "existing takeoff geometry is unreadable; inspect it before proposing more") from error
            if equal:
                raise HTTPException(409, {"message": "equivalent geometry already exists for this condition; inspect the existing takeoff instead of duplicating it",
                                          "candidate_id": candidate_id, "shape_id": existing.get("id")})
        shape = {"sheet_id": record["sheet_id"], "condition_id": condition_id, "measure_role": role,
                 "verts_norm": copy.deepcopy(record["geometry"]),
                 # Engine diagnostic labels are not source room assignments.
                 "label": "" if record["kind"] == "symbol_sweep" else record["label"],
                 **({"verts_norm_holes":copy.deepcopy(record["holes"])} if record.get("holes") else {}),
                 **({"raster_traced": True} if record["raster_traced"] else {})}
        if surface_height is not None:
            shape["height_ft"] = surface_height
        shapes.append({"shape": shape, "candidate_id": candidate_id, "dependencies": record["dependencies"],
                       **({"drywall_proposal": wall} if wall else {})})
    quantities = metrics(shapes, cond)
    if len(quantities) != len(shapes):
        raise HTTPException(503, "quantity verification did not cover every candidate; nothing proposed")
    for item, quantity in zip(shapes, quantities):
        basis = {"count": "count", "linear": "perimeter_lf", "floor_area": "area_sf", "surface_area": "area_sf"}[item["shape"]["measure_role"]]
        if not quantity.get(basis) or not math.isfinite(quantity[basis]):
            raise HTTPException(422, "candidate has no positive verified quantity; nothing proposed")
        item["computed"] = quantity
    return shapes


def from_shapes(project_id: str, ann: dict, ids: list[str], scope: str, metrics) -> list[str]:
    """``ids`` with every floor shape ID on the canvas (a pending proposal or an accepted shape) swapped for a fresh
    candidate of that shape's outline and cutouts, so combine_candidates can union, cut or clip the shapes themselves
    (2026-10-19: the chat could only relabel the floor model's proposals, never re-cut them). Candidate IDs pass through."""
    shapes = {s.get("id"): s for s in ann.get("shapes") or [] if s.get("id")}
    out = []
    for i in ids:
        s = shapes.get(i) if isinstance(i, str) and not i.startswith("cand_") else None
        if s is None:
            out.append(i)
            continue
        if (s.get("measure_role") or "floor_area") != "floor_area" or len(s.get("verts_norm") or []) < 3:
            raise HTTPException(422, f"shape {i} is not a floor area; only floor shapes combine by shape ID")
        sheet = s["sheet_id"]
        row = {"verts_norm": copy.deepcopy(s["verts_norm"]), "room": str(s.get("label") or "")}
        if s.get("verts_norm_holes"):
            row["holes_norm"] = copy.deepcopy(s["verts_norm_holes"])
        snap = snapshot(project_id, sheet, ann)
        got = register(project_id, ann, {"sheet": sheet, "rooms": [row], "engine": "shape"}, "shape", scope,
                       {snap["sheet_id"]: snap}, metrics)
        cid = next((r.get("candidate_id") for r in got.get("rooms") or [] if r.get("candidate_id")), None)
        if not cid:
            reason = next((r.get("withheld_reason") for r in got.get("rooms") or [] if r.get("withheld_reason")), "unreadable outline")
            raise HTTPException(422, f"shape {i} cannot be combined: {reason}")
        ann[KEY][cid]["evidence"]["shape_id"] = i
        out.append(cid)
    return out


def combine(project_id: str, ann: dict, ids: list[str], op: str, scope: str, metrics, gap_ft: float = 0.0,
            scope_candidate_id: str | None = None, min_piece_area_sf: float = 0.0) -> dict:
    """Server-side geometry on candidate IDs, so the chat fixes a room without typing coordinates.
    union: join rooms (gap_ft closes wall gaps up to that width between them); difference: the first candidate minus the rest;
    intersection: keep only area common to every selected candidate, without gap closure.
    (cut a hall out of a corridor the model merged). Every resulting piece over 1 SF becomes a new candidate on the same sheet,
    checked against the sources' dependency snapshot (fetch is fresh: expiry, source, calibration)."""
    from shapely.geometry import Polygon
    from shapely.ops import unary_union
    from shapely import affinity
    from shapely.errors import GEOSException
    if op not in ("union", "difference", "intersection", "split"):
        raise HTTPException(422, "op is union, difference, intersection or split")
    if not (len(ids) == 1 if op == "split" else 2 <= len(ids) <= 50) or len(set(ids)) != len(ids):
        raise HTTPException(422, "Split needs one linear ID; other operations need 2-50 distinct IDs")
    if isinstance(min_piece_area_sf, bool) or not math.isfinite(min_piece_area_sf) or not 0 <= min_piece_area_sf <= 1:
        raise HTTPException(422, "min_piece_area_sf must be 0-1 SF; zero preserves every positive-area piece")
    if isinstance(gap_ft, bool) or not math.isfinite(gap_ft) or not 0 <= gap_ft <= 2:
        raise HTTPException(422, "gap_ft is 0-2 ft")
    if op != "union" and gap_ft:
        raise HTTPException(422, "gap_ft is supported only for union")
    if scope_candidate_id in ids:
        raise HTTPException(422, "Scope boundary must be separate from the repair operands")
    ids = from_shapes(project_id, ann, ids, scope, metrics)
    if scope_candidate_id:
        scope_candidate_id = from_shapes(project_id, ann, [scope_candidate_id], scope, metrics)[0]
    require_visible(project_id, ann, ids + ([scope_candidate_id] if scope_candidate_id else []), scope)
    if fetch(project_id, ann, ids[0], scope)["measure_role"] == "linear":
        if min_piece_area_sf:
            raise HTTPException(422, "min_piece_area_sf applies only to area operations")
        from agent_runtime.linear_repair import combine
        return combine(project_id, ann, ids, op, scope, metrics, gap_ft, scope_candidate_id)
    if op == "split":
        raise HTTPException(422, "Split requires a linear candidate")
    from agent_runtime.geometry_diagnostics import area_records, location, region_summary, page_coordinates
    recs, polys, fx, fy = area_records(project_id, ann, [*ids, *([scope_candidate_id] if scope_candidate_id else [])], scope)
    scope_geometry = polys.pop() if scope_candidate_id else None
    sheet, dep = recs[0]["sheet_id"], recs[0]["dependencies"]
    to_ft = lambda g: affinity.scale(g, fx, fy, origin=(0, 0))
    try:
        before = unary_union(polys) if op == "union" else polys[0]
        if op == "union":
            g = unary_union([q.buffer(gap_ft / 2, join_style=2) for q in polys]).buffer(-gap_ft / 2, join_style=2) if gap_ft else before
        elif op == "difference":
            g = polys[0].difference(unary_union(polys[1:]))
        else:
            g = polys[0]
            for polygon in polys[1:]:
                g = g.intersection(polygon)
    except GEOSException as error:
        raise HTTPException(422, "Area repair failed; refine the source-backed selection") from error
    parts = [g] if g.geom_type == "Polygon" else [q for q in getattr(g, "geoms", []) if q.geom_type == "Polygon"]
    if len(parts) > 50:
        raise HTTPException(422, "Repair creates more than 50 pieces; refine the selection")
    rows, slivers, sliver_sf, discarded = [], 0, 0.0, []
    normalized = page_coordinates(recs, fx, fy)
    for q in parts:
        if q.is_empty:
            continue
        if q.area < min_piece_area_sf:
            slivers += 1
            sliver_sf += q.area
            discarded.append(q)
            continue
        # Keep the operation's derived precision. Six-decimal page rounding
        # moved valid cutouts onto exteriors and created real A-102 residuals
        # on subsequent subtraction. Registration validates the full topology.
        ring = lambda c: normalized(list(c.coords)[:-1])
        row = {"verts_norm": ring(q.exterior), "room": ""}
        if q.interiors:
            row["holes_norm"] = [ring(i) for i in q.interiors]
        rows.append(row)
    staged = copy.deepcopy(ann)
    out = register(project_id, staged, {"sheet": sheet, "rooms": rows, "engine": f"combine:{op}"}, "combine_candidates", scope,
                   {dep["sheet_id"]: dep}, metrics)
    if out["candidate_count"] != len(rows):
        reason = next((row["withheld_reason"] for row in out["rooms"] if row.get("withheld_reason")), "unsupported geometry")
        raise HTTPException(422, f"Area repair could not retain every piece: {reason}. Refine the selection; no repair saved")
    # Empty repairs still report source-bound quantities even though register()
    # had no result rows whose dependencies it could check.
    if snapshot(project_id, sheet, staged) != dep:
        raise HTTPException(409, "Source or calibration changed during repair; reanalyze")
    out.update(op=op, sources=ids, pieces=len(rows), slivers_dropped=slivers)
    result_records = [r for r in staged[KEY].values() if r["analysis_id"] == out["analysis_id"]]
    after = unary_union([to_ft(Polygon(r["geometry"], r.get("holes"))) for r in result_records])
    added, removed = after.difference(before), before.difference(after)
    affected = added.union(removed)
    effect = {"op": op, "source_candidate_ids": ids, "result_candidate_ids": [r["candidate_id"] for r in result_records],
              "source_hash": dep["source_hash"], "dependency_hash": digest(dep),
              "before_area_sf": round(before.area, 6), "after_area_sf": round(after.area, 6),
              "delta_area_sf": round(after.area - before.area, 6),
              "added_area_sf": round(added.area, 6),
              "removed_area_sf": round(removed.area, 6),
              "added": region_summary(added, fx, fy), "removed": region_summary(removed, fx, fy),
              "dropped_sliver_area_sf": round(sliver_sf, 6), "gap_ft": gap_ft,
              "min_piece_area_sf": min_piece_area_sf,
              "discarded": region_summary(unary_union(discarded), fx, fy),
              "location": location(affected if not affected.is_empty else before.union(after), fx, fy),
              "semantic_verification": "not_graded"}
    if scope_geometry is not None:
        effect["scope_after"] = {"scope_candidate_id": scope_candidate_id,
            "selected_candidate_ids": effect["result_candidate_ids"],
            "scope_area_sf": round(scope_geometry.area, 6),
            "covered_area_sf": round(scope_geometry.intersection(after).area, 6),
            "uncovered_area_sf": round(scope_geometry.difference(after).area, 6),
            "outside_scope_area_sf": round(after.difference(scope_geometry).area, 6),
            "semantic_verification": "not_graded", "completion_allowed": False}
    out["repair"] = effect
    out["next"] += " Coverage before this repair is stale for its results. Use repair.scope_after, or inspect the new result IDs with the explicit scope before reporting current uncovered area."
    for record in result_records:
        record["repair"] = copy.deepcopy(effect)
    if op == "union" and len(rows) > 1:
        out["note"] = "the rooms did not touch: several pieces came back. Pass gap_ft (wall thickness, about 0.5) to join across a wall."
    ann[KEY] = staged[KEY]
    return out


OPEN_AREA_MIN_SF = 20.0      # a leftover piece smaller than this is wall/door slivers between proposed rooms, not floor
OPEN_AREA_OPEN_FT = 0.25     # morphological opening: strips thinner than 2 x this (wall-face disagreements) drop out


def open_areas(project_id: str, ann: dict, merged_ids: list[str], scope: str, metrics,
               min_sf: float = OPEN_AREA_MIN_SF, exclude_norm: list | None = None) -> dict | None:
    """What is left of the floor model's merged rooms once every floor shape on their sheet comes out: the open area
    (lobby, corridor, teller line) that otherwise needs combine_candidates op difference from the chat, which a small
    model skips (live 2026-10-17, Office A801: ~1,800 SF of lobby and conference left "to draw by hand").

    Registered as combine_candidates pieces (holes kept: a proposed room inside the open area is its cutout), so they
    propose like any other candidate. None when no floor shape overlaps the merged rooms yet: the open area would be
    the merged room itself, and splitting it is still the chat's step. ``exclude_norm`` (page-fraction polygons) are
    taken too: spaces the room check dropped as no floor (an elevator, a chase) never come back inside the open area."""
    from shapely.geometry import Polygon
    from shapely.ops import unary_union
    from shapely import affinity
    from shapely.errors import GEOSException
    from agent_runtime.geometry_diagnostics import area_records, page_coordinates
    recs, polys, fx, fy = area_records(project_id, ann, merged_ids, scope)
    sheet, dep = recs[0]["sheet_id"], recs[0]["dependencies"]
    shapes = []
    for s in ann.get("shapes") or []:
        if s.get("sheet_id") != sheet or s.get("measure_role") != "floor_area":
            continue
        try:
            p = Polygon(s["verts_norm"], s.get("verts_norm_holes") or None).buffer(0)
        except (KeyError, TypeError, ValueError, GEOSException):
            continue
        if not p.is_empty:
            shapes.append(affinity.scale(p, fx, fy, origin=(0, 0)))
    for p in exclude_norm or []:
        try:
            q = p.buffer(0)
        except GEOSException:
            continue
        if not q.is_empty:
            shapes.append(affinity.scale(q, fx, fy, origin=(0, 0)))
    try:
        merged = unary_union(polys)
        taken = unary_union(shapes) if shapes else None
        if taken is None or merged.intersection(taken).area < 1.0:
            return None
        left = merged.difference(taken)
        w = OPEN_AREA_OPEN_FT
        left = left.buffer(-w, join_style=2).buffer(w, join_style=2).intersection(left)
    except GEOSException:
        return None
    parts = sorted((q for q in getattr(left, "geoms", [left]) if q.geom_type == "Polygon" and q.area >= min_sf),
                   key=lambda q: -q.area)[:20]
    summary = {"merged_area_sf": round(merged.area, 1), "covered_sf": round(merged.intersection(taken).area, 1),
               "open_area_sf": round(sum(q.area for q in parts), 1)}
    if not parts:
        return {**summary, "rooms": [], "candidate_count": 0}
    normalized = page_coordinates(recs, fx, fy)
    ring = lambda c: normalized(list(c.coords)[:-1])
    rows = []
    for q in parts:
        row = {"verts_norm": ring(q.exterior), "room": ""}
        if q.interiors:
            row["holes_norm"] = [ring(i) for i in q.interiors]
        rows.append(row)
    out = register(project_id, ann, {"sheet": sheet, "rooms": rows, "engine": "open_area"}, "combine_candidates", scope,
                   {dep["sheet_id"]: dep}, metrics)
    pieces = [affinity.scale(q, 1 / fx, 1 / fy, origin=(0, 0)) for q in parts]     # page fractions, for tag lookups
    for room, piece in zip(out.get("rooms", []), pieces):
        room["_piece_norm"] = piece
    return {**out, **summary, "sheet_id": sheet}
