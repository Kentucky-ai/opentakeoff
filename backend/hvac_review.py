"""Reconcile a finished HVAC job with the Plan Indexer's saved evidence.

A drawn tag is evidence to inspect, never an extra device. The model's original
tag, geometry and condition survive even when a nearby schedule entry differs.
"""
from __future__ import annotations

from collections import Counter, defaultdict
from math import dist, isfinite
import re

AIR = re.compile(r"\b(?:GRILLES?|DIFFUSERS?|REGISTERS?|AIR OUTLETS?|AIR DEVICES?)\b", re.I)
EQUIPMENT = re.compile(
    r"\b(?:HVAC|EQUIPMENT|FANS?|HEATERS?|AIR HANDLING|AIR TERMINAL|CHILLERS?|BOILERS?|"
    r"ROOFTOP|HEAT PUMPS?|CONDENSING|AIR CONDITIONING|ROOF VENTS?|VAV|FAN COIL)\b", re.I)
EXCLUDE = re.compile(r"\b(?:ELECTRICAL|PLUMBING|LIGHTING|PANELBOARD|LEGEND|ABBREVIATIONS?)\b", re.I)
SPECS = re.compile(r"MODEL|MANUFACTURER|SIZE|FACE|CFM|MOUNT|CAPACITY|DESCRIPTION|DUCT CONN", re.I)
RADIUS_FT = 5.0
MARGIN_FT = 1.0


def _key(value):
    return re.sub(r"[^A-Z0-9]", "", str(value or "").upper())


def _box(value):
    return (isinstance(value, list) and len(value) == 4
            and all(isinstance(n, (float, int)) and 0 <= n <= 1 for n in value)
            and value[0] < value[2] and value[1] < value[3])


def _sources(record, sheet):
    from canvas_export import _parse_key
    rows, anchors = defaultdict(list), []
    entities = record.get("entities") or {}
    conflicts = {c.get("about") for c in record.get("conflicts") or []}
    for row in entities.values():
        if row.get("kind") != "row":
            continue
        facts = row.get("facts") or {}
        title = str(facts.get("table_title") or "")
        kind = "grille" if AIR.search(title) else "equipment" if EQUIPMENT.search(title) else None
        mark = str(facts.get("key") or "").strip()
        if not kind or not _key(mark) or EXCLUDE.search(title):
            continue
        specs = {str(k)[:60]: str(v)[:120] for k, v in (facts.get("cells") or {}).items()
                 if v and SPECS.search(str(k))}
        rows[kind, _key(mark)].append({
            "mark": mark[:60], "table": title[:150], "sheet": facts.get("sheet") or next(iter(row.get("sheet_ids") or []), ""),
            "row_id": row["id"], "specs": dict(list(specs.items())[:8]),
            "disputed": row["id"] in conflicts or row.get("status") == "conflict",
        })
    seen = set()
    for code in entities.values():
        if code.get("kind") != "code":
            continue
        key = _key(code.get("key"))
        kinds = [kind for kind in ("grille", "equipment") if (kind, key) in rows]
        if not kinds:
            continue
        for source in code.get("sources") or []:
            box = source.get("bbox_norm")
            if (source.get("via") != "drawn_tag" or not _box(box)
                    or _parse_key(source.get("sheet_id") or "") != _parse_key(sheet)):
                continue
            if (key, tuple(box)) in seen:
                continue
            seen.add((key, tuple(box)))
            choices = [r for kind in kinds for r in rows[kind, key]]
            ambiguous = (len(choices) != 1 or choices[0]["disputed"] or code.get("id") in conflicts
                         or code.get("status") == "conflict")
            anchors.append({"kind": kinds[0], "box": box, "key": key, "schedule": choices[0],
                            "ambiguous": ambiguous, "alternatives": [r["row_id"] for r in choices[1:6]]})
    return rows, anchors


def mark_for_review(row, reason):
    row["review"] = True
    row["review_note"] = " · ".join(filter(None, (row.get("review_note"), reason)))
    if not row["label"].endswith(" (check)"):
        row["label"] += " (check)"


def _nearest(candidates):
    ranked = sorted(candidates)
    if not ranked or len(ranked) > 1 and ranked[1][0] - ranked[0][0] < MARGIN_FT:
        return None
    return ranked[0][1]


def _saved_notes(project_dir, sheet, before):
    """Read just the current indexed sheet's cached blocks. Never fetch a job on a status poll."""
    from canvas_export import _parse_key
    import json
    import sheet_image
    name, page = _parse_key(sheet)
    root = (project_dir / "source").resolve()
    source = (root / name).resolve()
    if source.parent != root or page != before.get("page"):
        return []
    try:
        blocks = json.loads(sheet_image._blocks_file(source).read_text())[page]
    except (OSError, ValueError, IndexError, TypeError, KeyError):
        return []
    return _display_notes(blocks, before)


def _display_notes(blocks, before):
    """Block coordinates are in unrotated PDF points. Return normalized display boxes."""
    dims = before["dims"]
    w, h = dims["w"] / 2, dims["h"] / 2
    rotation = before.get("rotation", 0)
    if not isinstance(blocks, list) or rotation not in (0, 90, 180, 270):
        return []
    notes, seen = [], set()
    for entry in blocks:
        if not isinstance(entry, list) or len(entry) < 5 or not isinstance(entry[4], str):
            continue
        if not all(isinstance(z, (int, float)) and isfinite(z) for z in entry[:4]):
            continue
        text = entry[4].strip().upper()
        if not text or len(text) > 70:
            continue
        x, y, r, b = entry[:4]
        if rotation == 90:
            x, y, r, b = w - b, x, w - y, r
        elif rotation == 180:
            x, y, r, b = w - r, h - b, w - x, h - y
        elif rotation == 270:
            x, y, r, b = y, h - r, b, h - x
        box = [round(x / w, 6), round(y / h, 6), round(r / w, 6), round(b / h, 6)]
        key = (text, round(x), round(y))
        if _box(box) and key not in seen:
            notes.append((text, box))
            seen.add(key)
    return notes


def _note_checks(rows, anchors, notes, feet, sheet, record):
    """Only independent review cues. TYP may overlap counted equipment or other leaders."""
    from canvas_export import _parse_key
    extras, repeats = [], []
    named = {a["key"] for a in anchors}
    ambiguous = {c.get("about") for c in record.get("conflicts") or []}
    excluded = {_key(c.get("key")) for c in record["entities"].values() if c.get("kind") == "code"
                and (c.get("status") == "conflict" or c.get("id") in ambiguous)}
    for text, box in notes:
        repeat = re.fullmatch(r"TYP\.?\s*\(\s*([1-9]\d?)\s*\)(?:\s+\d+)?", text)
        if repeat:
            repeats.append((box, int(repeat[1])))
            continue
        if not re.fullmatch(r"[A-Z][A-Z0-9-]{1,15}", text):
            continue
        key = _key(text)
        if key in named or key in excluded or key in {"SA", "RA", "EA", "OA", "CD"}:
            continue
        options = [(kind, row) for kind in ("grille", "equipment") for row in rows.get((kind, key), [])]
        if len(options) != 1:
            continue
        kind, row = options[0]
        if (row["disputed"] or row["mark"].upper() != text
                or _parse_key(row["sheet"]) == _parse_key(sheet)):
            continue
        extras.append({"kind": kind, "mark": row["mark"], "sheet": row["sheet"], "row_id": row["row_id"],
                       "box": box, "reason": "text_only"})
    grouped = {}
    for box, n in repeats:
        choices = []
        for i, anchor in enumerate(anchors):
            mark = anchor["box"]
            if anchor["ambiguous"] or not (mark[1] < box[3] and box[1] < mark[3]):
                continue
            gap = (box[0] - mark[2]) * feet[0]
            if 0 <= gap <= RADIUS_FT:
                choices.append(i)
        if len(choices) == 1:
            grouped.setdefault(choices[0], set()).add(n)
    return extras, {i: next(iter(ns)) for i, ns in grouped.items() if len(ns) == 1}


def reconcile(record, sheet, markers, feet, notes=()):
    """Use mutual nearest matches only. Leave competing anchors and unsupported matches open."""
    rows, anchors = _sources(record, sheet)
    extras, repeats = _note_checks(rows, anchors, notes, feet, sheet, record)
    paired, issues = {}, list(extras)
    devices = {i: row for i, row in enumerate(markers) if row["condition"] in ("grille", "equipment")}
    by_cell = defaultdict(list)

    def cell(x, y):
        return int(x // RADIUS_FT), int(y // RADIUS_FT)

    for i, row in devices.items():
        x, y = row["center_norm"]
        point = x * feet[0], y * feet[1]
        by_cell[cell(*point)].append((i, point))
    near_marker, near_tag = defaultdict(list), defaultdict(list)
    for j, anchor in enumerate(anchors):
        if anchor["ambiguous"] or j in repeats:
            continue
        x0, y0, x1, y1 = anchor["box"]
        point = (x0 + x1) * feet[0] / 2, (y0 + y1) * feet[1] / 2
        cx, cy = cell(*point)
        for col in range(cx - 1, cx + 2):
            for line in range(cy - 1, cy + 2):
                for i, center in by_cell.get((col, line), ()):
                    d = dist(point, center)
                    if devices[i]["condition"] == anchor["kind"] and d <= RADIUS_FT:
                        near_tag[j].append((d, i))
                        near_marker[i].append((d, j))

    for j, a in enumerate(anchors):
        i = _nearest(near_tag[j])
        entry = {"kind": a["kind"], "mark": a["schedule"]["mark"], "box": a["box"],
                 "sheet": a["schedule"]["sheet"]}
        if j in repeats:
            issues.append({**entry, "reason": "repeat_note", "typ": repeats[j], "row_id": a["schedule"]["row_id"]})
        elif a["ambiguous"]:
            issues.append({**entry, "reason": "ambiguous_schedule", "rows": [a["schedule"]["row_id"], *a["alternatives"]]})
        elif i is None or _nearest(near_marker[i]) != j:
            issues.append({**entry, "reason": "ambiguous_location" if near_tag[j] else "no_device",
                           "row_id": a["schedule"]["row_id"]})
        else:
            row = devices[i]
            same = _key(row.get("tag")) == a["key"]
            reason = "agrees" if same else "different_tag" if row.get("tag") else "missing_tag"
            paired[i] = {**a["schedule"], "tag_box": a["box"], "distance_ft": round(min(near_tag[j])[0], 2),
                         "basis": "nearby_tag", "status": reason}
            if not same:
                mark_for_review(row, "Check nearby schedule mark " + entry["mark"])
                issues.append({**entry, "reason": reason, "model_tag": row.get("tag"),
                               "center": row["center_norm"], "row_id": a["schedule"]["row_id"]})
    for i, row in devices.items():
        if i in paired:
            row["schedule"] = paired[i]
            continue
        # A matching string alone is a lookup hint. SA/RA, for example, can name services.
        options = rows.get((row["condition"], _key(row.get("tag"))), [])
        if len(options) == 1 and not options[0]["disputed"]:
            row["schedule"] = {**options[0], "basis": "model_tag_only", "status": "unverified"}
    return {"state": "ready" if rows else "no_schedules", "tags": len(anchors) + len(extras), "paired": len(paired),
            "agreed": sum(r["status"] == "agrees" for r in paired.values()),
            "devices_without_anchor": len(devices) - len(paired), "issues": issues}


def _legend_evidence(record, built):
    """A unique, literal legend key can explain a label. Never infer a count from a swatch."""
    legends = defaultdict(list)
    for item in (record.get("entities") or {}).values():
        if item.get("kind") != "legend" or item.get("status") == "conflict":
            continue
        facts = item.get("facts") or {}
        key = str(facts.get("code") or "").strip().upper()
        if key and facts.get("description"):
            legends[key].append({"code": key, "description": str(facts["description"])[:120],
                                 "sheet": next(iter(item.get("sheet_ids") or []), ""), "id": item["id"]})
    count = 0
    for row in built["runs"] + built["markers"]:
        key = str(row.get("service") or row.get("tag") or "").strip().upper()
        entries = legends.get(key, [])
        if len(entries) == 1:
            row["legend"] = entries[0]
            count += 1
    return count


def check_result(built, project_dir, rec):
    return index_review(built, project_dir, rec)[0]


def index_review(built, project_dir, rec):
    """Use only the paid, current record. Ordinary HVAC runs work without this separate extension."""
    import plan_reading
    from project_record import storage
    if not plan_reading.allowed():
        return {"state": "indexer_required", "issues": []}, {}
    record = storage.load(project_dir)
    if not record or record.get("state") != "ready":
        return {"state": "no_index", "issues": []}, {}
    if "derive" in storage.stale_parts(record, storage.current_key(project_dir)):
        return {"state": "stale", "issues": []}, {}
    sheet = rec["sheet_id"]
    before = rec["before"].get(sheet) or {}
    dims = before.get("dims") or {}
    # Candidate dimensions use the displayed, rotated page at two pixels per PDF point.
    upp = before.get("upp") or 0
    feet = tuple(float(dims.get(k) or 0) * upp for k in ("w", "h"))
    if not all(isfinite(v) and v > 0 for v in feet):
        return {"state": "no_scale", "issues": []}, {}
    review = reconcile(record, sheet, built["markers"], feet, _saved_notes(project_dir, sheet, before))
    review["legend_hints"] = _legend_evidence(record, built)
    return review, record


def estimate_review(shapes, conditions):
    """Return a confirmation tied to this exact set of kept, unresolved quantities."""
    from agent_runtime.receipts import digest
    held = []
    for shape in shapes:
        origin = shape.get("origin") or {}
        item = origin.get("hvac") or {}
        reasons = item.get("estimate_checks")
        if not reasons or origin.get("reviewed") is False:
            continue
        condition = conditions.get(shape.get("condition_id")) or {}
        held.append((shape.get("id"), shape.get("sheet_id"), condition.get("finish_tag"),
                     shape.get("computed"), reasons, shape.get("verts_norm"), shape.get("condition_id")))
    if not held:
        return None
    counts = Counter(reason for entry in held for reason in entry[4])
    names = sorted({str(r[2] or "Unnamed") for r in held})
    return {"code": "hvac_review_required", "fingerprint": digest(held), "count": len(held),
            "reasons": dict(counts), "conditions": names[:12],
            "message": f"Check {len(held)} kept HVAC quantities before sending to the estimate. "
                       "Open the canvas and choose Save to estimate to review them."}


def review_areas(built, audit, checks, review):
    """Group exceptions spatially so reviewers can inspect one area at a time.

    Internal totals catch dropped items, never omissions shared by every model output.
    Only compare to schedule marks when that independent source is current.
    """
    from hvac_model import sheet_lf
    zones = {}
    devices = Counter()
    missing = Counter()
    unpaired = Counter()

    def add(x, y, key, lf=None):
        col, row = min(int(x * 6), 5), min(int(y * 4), 3)
        cell = f"{chr(65 + col)}{row + 1}"
        area = zones.setdefault(cell, {
            "area": cell, "box": [round(v, 5) for v in (col / 6, row / 4, (col + 1) / 6, (row + 1) / 4)],
            "runs": 0, "known_lf": 0, "devices": 0, "marks": 0,
        })
        area[key] += 1
        if lf is not None and isfinite(lf):
            area["known_lf"] += lf

    for run in built["runs"]:
        if not run.get("estimate_checks"):
            continue
        if "missing_size" in run["estimate_checks"]:
            missing["pipe" if run["condition"] == "pipe" else "duct"] += 1
        points = run["points_norm"]
        x, y = (sum(coords) / len(points) for coords in zip(*points))
        add(x, y, "runs", sheet_lf(run))
    for item in built["markers"]:
        kind = item["condition"]
        if kind not in ("grille", "equipment"):
            continue
        devices[kind] += 1
        if (item.get("schedule") or {}).get("basis") != "nearby_tag":
            unpaired[kind] += 1
            add(*item["center_norm"], "devices")
    for issue in review["issues"]:
        x, y, r, b = issue["box"]
        add((x + r) / 2, (y + b) / 2, "marks")
    differences = {}
    for kind, key in (("grille", "n_grd"), ("equipment", "n_equip")):
        count = audit.get(key)
        if isinstance(count, int) and count != devices[kind]:
            differences[kind] = {"reported": count, "located": devices[kind]}
    for area in zones.values():
        area["known_lf"] = round(area["known_lf"], 1)
    ordered = sorted(zones.values(), key=lambda z: (-z["known_lf"], -z["marks"], -z["devices"], z["area"]))
    exceptions = bool(ordered or differences or checks.get("skipped_items") or checks.get("length_differences")
                      or checks.get("flex_material_difference") or checks.get("flex_paths_invalid"))
    return {"status": "review" if exceptions else "unverified", "index_state": review["state"],
            "unsized": dict(missing), "unpaired": dict(unpaired), "count_differences": differences,
            "areas": ordered, "coverage_verified": False}
