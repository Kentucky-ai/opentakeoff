"""What the Doors panel shows (2026-11-01, doors lane): the record's openings reconciled across the plan, the schedule and the hardware spec.

Read from the record and the index's caches, so no plan PDF is opened and no model runs. A door estimator gets every opening with where it
came from, and only the questions the documents leave open:
  schedule_only   a door schedule row with no door found on the architectural plans
  plan_only       a swing on a main architectural plan with no door number and no schedule row
  hardware_set    the schedule puts a door on a set the specification lists for other doors"""
from __future__ import annotations
import durable

import json
import os
import re
import time
from pathlib import Path

from . import doors_placed

ARCH = re.compile(r"^(A|I)", re.I)
# A specification paragraph: "A. Set 2 (office and conference, 105, 106B): 3 hinges, office lockset, ..."
SET_PARAGRAPH = re.compile(r"(?:^|\s)[A-Z]\.\s+Set\s+(\w+)\s+\((.*?)\):\s*(.*?)(?=\s[A-Z]\.\s+Set\s+\w+\s+\(|\s\d\.\d\s|\s*$)", re.S)
DOOR_NO = re.compile(r"(?:^|,\s*)(\d{2,4}[A-Z]?)(?=\s*(?:,|$))")
COLUMNS = {"from": ("FROM",), "to": ("TO ROOM", "TO"), "width": ("W",), "height": ("HT", "H"), "door_type": ("DOOR TYPE", "TYPE"), "material": ("MATL", "MATERIAL"),
           "finish": ("FINISH",), "glass": ("GLASS", "GLAZING"), "rating": ("RATING", "RATIN", "FIRE"), "hardware": ("HARDWARE", "HW")}


def _spec_cache(project_dir, sha):
    return Path(project_dir) / "index" / "door_reader" / f"{sha}.sets-v2.json"


def spec_sources(files):
    return [f for f in files if not f.get("superseded_by") and f.get("kind") != "attachment"
            and str(f.get("name", "")).lower().endswith(".pdf")
            and re.fullmatch(r"[0-9a-f]{16,64}", str(f.get("sha256", "")))]


def spec_state(project_dir, f):
    try:
        got = json.loads(_spec_cache(project_dir, f["sha256"]).read_text())
        if isinstance(got, dict) and isinstance(got.get("sets"), list):
            return got
    except (OSError, ValueError):
        pass
    return None


def spec_sets(project_dir: Path, files: list[dict]) -> dict:
    """Cache only. Source PDFs are read by the detached door worker, never a panel request."""
    out = {}
    for f in spec_sources(files):
        for s in (spec_state(project_dir, f) or {}).get("sets", []):
            out.setdefault(s["set"], s)
    return out


def prepare_spec(project_dir, f, deadline):
    if spec_state(project_dir, f) is not None:
        return
    got = _read_sets(Path(project_dir) / "source" / Path(f["name"]).name, deadline)
    doors_placed._atomic_json(_spec_cache(project_dir, f["sha256"]), got)


def _read_sets(path: Path, deadline=None) -> dict:
    import pdfdoc
    sets, read, total = [], 0, 0
    deadline = deadline if deadline is not None else time.monotonic() + 120
    try:
        with pdfdoc.open_pdf(path) as doc:
            total = doc.page_count
            for p in range(total):
                if time.monotonic() >= deadline:
                    return {"sets": sets, "status": "partial", "pages_read": read, "pages_total": total}
                text = doc[p].get_text() or ""
                read += 1
                if not re.search(r"HARDWARE\s+SETS", text, re.I) or not re.search(r"08\s*71\s*00", text):
                    continue
                flat = re.sub(r"\s+", " ", text[re.search(r"HARDWARE\s+SETS", text, re.I).end():])
                for m in SET_PARAGRAPH.finditer(flat):
                    what = m.group(2)
                    sets.append({"set": m.group(1), "label": DOOR_NO.sub("", what).strip(" ,"), "doors": DOOR_NO.findall(what),
                                 "items": [x.strip(" .") for x in m.group(3).split(",") if x.strip(" .")],
                                 "ref": "08 71 00", "file": path.name, "page": p + 1})
    except Exception:   # noqa: BLE001 - preserve incomplete coverage for the review panel
        return {"sets": sets, "status": "failed", "pages_read": read, "pages_total": total}
    return {"sets": sets, "status": "read", "pages_read": read, "pages_total": total}


def _cell(cells: dict, field: str) -> str:
    names = COLUMNS[field]
    for col, value in cells.items():
        words = re.sub(r"[^A-Z ]", " ", str(col).upper()).split()
        if field == "door_type" and "FRAME" in words:
            continue
        if any(n in words or (" " in n and n in " ".join(words)) for n in names):
            text = str(value or "").strip()
            if text:
                return text
    return ""


ANSWERS_FILE = "door_suite_answers.json"
MANY_UNTAGGED = 5


def read_answers(project_dir) -> dict:
    try:
        got = json.loads((Path(project_dir) / ANSWERS_FILE).read_text())
        return got if isinstance(got, dict) else {}
    except (OSError, ValueError):
        return {}


def excluded_marks(project_dir) -> set[str]:
    return {key.removeprefix("schedule:").upper() for key, value in read_answers(project_dir).items()
            if key.startswith("schedule:") and isinstance(value, dict)
            and value.get("answer") == "Not in this phase, leave out"}


def reviewed_read(project_dir, sheet, read):
    """Apply saved scope exclusions to door takeoff only. Floor boundaries still use the unmodified door cache."""
    from . import storage
    record = storage.load(Path(project_dir)) or {}
    entities = record.get("entities") or {}
    if isinstance(entities, list):
        entities = {e["id"]: e for e in entities}
    answers = read_answers(project_dir)
    marks = excluded_marks(project_dir)
    omitted = set()
    for key, e in entities.items():
        f = e.get("facts") or {}
        if e.get("kind") != "door_placed":
            continue
        if str(f.get("mark") or "").upper() in marks or (answers.get(key) or {}).get("answer") == "Existing, leave out" \
                or (not f.get("mark") and (answers.get("untagged:" + str(f.get("sheet"))) or {}).get("answer") == "Leave them out"):
            omitted.add(f.get("same_as") or key)
    omitted |= {key for key, e in entities.items() if (e.get("facts") or {}).get("same_as") in omitted}
    return {**read, "doors": [d for i, d in enumerate(read.get("doors") or []) if f"door_placed:{sheet}:{i}" not in omitted]}


def save_answer(project_dir, question: str, answer: str, by: str = "") -> dict:
    """A person's answer to one question. It is kept beside the project, so a record rebuild does not lose it."""
    got = read_answers(project_dir)
    if answer:
        got[str(question)[:200]] = {"answer": str(answer)[:300], "by": str(by)[:120]}
    else:
        got.pop(str(question)[:200], None)
    path = Path(project_dir) / ANSWERS_FILE
    tmp = path.with_name(f".{path.name}.{os.getpid()}.tmp")
    tmp.write_text(json.dumps(got))
    durable.replace(tmp, path)
    return got


def _reading(record: dict, project_dir) -> bool:
    """Doors are still on their way: the background read is running, or it has published pages the record does not hold yet. The record
    is only ever written by this server, so a record behind the door cache is queued for a rebuild of its plans part here."""
    if doors_placed.reading(project_dir):
        return True
    if doors_placed.record_behind(record, project_dir):
        from . import storage
        return storage.refresh_dir(Path(project_dir), "plans")
    return False


def build(record: dict, project_dir, files: list[dict]) -> dict:
    ents = record.get("entities") or {}
    ents = ents if isinstance(ents, dict) else {e["id"]: e for e in ents}
    links = record.get("links") or {}
    links = list(links.values()) if isinstance(links, dict) else links
    placed = [e for e in ents.values() if e.get("kind") == "door_placed"]
    reading = _reading(record, project_dir)
    sheet = lambda k: (ents.get(f"sheet:{k}") or {}).get("facts") or {}  # noqa: E731
    number = lambda k: sheet(k).get("number") or k  # noqa: E731
    row_of, hw_of, on_sheet = {}, {}, {}
    for lk in links:
        src = str(lk.get("from") or "")
        if not src.startswith("opening:"):
            continue
        if lk.get("rel") == "defined_by" and str(lk.get("to")).startswith("row:"):
            row_of.setdefault(src, ents.get(lk["to"]))
        elif lk.get("rel") == "hardware" and str(lk.get("to")).startswith("hardware_set:"):
            hw_of.setdefault(src, (ents.get(lk["to"]) or {}).get("facts", {}).get("set"))
    for e in placed:
        f = e["facts"]
        if f.get("mark"):
            on_sheet.setdefault(f["mark"].upper(), []).append(e)
    arch = lambda k: bool(ARCH.match(str(number(k))))  # noqa: E731
    sets = spec_sets(project_dir, files)
    spec_coverage = [{"file": f["name"], **{k: v for k, v in (spec_state(project_dir, f) or {"status": "pending"}).items() if k != "sets"}}
                     for f in spec_sources(files)]
    coverage = ((record.get("parts") or {}).get("plans") or {}).get("doors") or {}
    from .door_elevations import type_keys
    elevation_sources = ((record.get("parts") or {}).get("plans") or {}).get("door_elevations") or {}
    from collab import workspace
    from schedule_review import key as review_key
    review = workspace.read_json(Path(project_dir) / "schedule_review.json") or {}
    reviewed_cells = review.get("cells") or {}
    openings = []
    questions = []
    for oid, e in sorted(ents.items()):
        if e.get("kind") != "opening" or (e.get("facts") or {}).get("type") != "door":
            continue
        mark = str(e["facts"].get("mark") or e.get("key"))
        row = row_of.get(oid) or {}
        rf = row.get("facts") or {}
        # Start with printed values even if the record already carries an older review.
        cells = {**(rf.get("cells") or {}), **(rf.get("cells_printed") or {})}
        for col, printed in list(cells.items()):
            hit = reviewed_cells.get(review_key(rf.get("sheet"), rf.get("table_title") or "DOOR SCHEDULE", rf.get("key") or mark, col)) or {}
            if hit.get("value") and hit.get("fingerprint") == " ".join(str(printed or "").split())[:400]:
                cells[col] = hit["value"]
        hw = _cell(cells, "hardware") or hw_of.get(oid)
        spots = [p for p in on_sheet.get(mark.upper(), []) if arch(p["facts"]["sheet"])]
        spec = sets.get(str(hw))
        box = None
        boxes = list((rf.get("cell_bbox") or {}).values())
        if boxes:
            box = [min(b[0] for b in boxes), min(b[1] for b in boxes), max(b[2] for b in boxes), max(b[3] for b in boxes)]
        o = {"mark": mark, "hardware_set": hw, "row_sheet": rf.get("sheet"), "row_box": box, "sheets": sorted({p["facts"]["sheet"] for p in spots}),
             "door_id": spots[0]["id"] if spots else None, "spec_agrees": (mark in spec["doors"]) if spec and spec.get("doors") else None,
             **{k: _cell(cells, k) for k in ("from", "to", "width", "height", "door_type", "material", "finish", "glass", "rating")}}
        o.update(row_title=rf.get("table_title") or "DOOR SCHEDULE", row_key=rf.get("key") or mark,
                 door_type=o["door_type"] or e["facts"].get("door_type"), frame_type=e["facts"].get("frame_type") or "")
        o["elevations"] = [v for k in sorted(type_keys(o["door_type"])) for v in elevation_sources.get(k, [])]
        openings.append(o)
        if not spots:
            questions.append({"id": f"schedule:{mark}", "kind": "schedule_only", "mark": mark,
                              "text": f"Door {mark} is on the schedule, but no door was found for it on the plans.", "sheet": rf.get("sheet"), "box": box})
        if o["spec_agrees"] is False:
            others = [d for d in spec["doors"] if d != mark]
            questions.append({"id": f"hardware:{mark}", "kind": "hardware_set", "mark": mark, "set": hw, "door_id": o["door_id"],
                              "text": f"Door {mark} is on hardware set {hw} in the schedule, but the specification lists set {hw} for {', '.join(others)} only.",
                              "sheet": rf.get("sheet"), "box": box})
    # main architectural plans: the sheets holding the marks; enlarged plans and code plans repeat them and are not asked about
    counts = {}
    for e in placed:
        k = e["facts"]["sheet"]
        if e["facts"].get("mark") and arch(k) and not str(number(k)).upper().startswith("G"):
            counts[k] = counts.get(k, 0) + 1
    top = max(counts.values(), default=0)
    main = {k for k, n in counts.items() if n >= max(1, 0.5 * top)}
    untagged = {}
    for e in placed:
        if e["facts"]["sheet"] in main and not e["facts"].get("mark") and e["facts"].get("counted", True):   # a repeat of a door counted on another sheet is not asked about twice
            untagged.setdefault(e["facts"]["sheet"], []).append(e)
    for key, found in untagged.items():
        if len(found) > MANY_UNTAGGED:      # unit plans often number no doors: one question for the sheet, not one per door
            questions.append({"id": f"untagged:{key}", "kind": "plan_only_many", "sheet": key, "doors": [e["id"] for e in found],
                              "text": f"{len(found)} door swings on {number(key)} have no door number or schedule row. Unit plans often leave them unnumbered."})
            continue
        for e in found:
            questions.append({"id": e["id"], "kind": "plan_only", "door_id": e["id"], "sheet": key, "box": e["facts"]["box_norm"],
                              "text": f"A door swing on {number(key)} has no door number and no schedule row."})
    doors = [{"id": e["id"], "sheet": e["facts"]["sheet"], "mark": e["facts"].get("mark"), "kind": e["facts"]["kind"], "box": e["facts"]["box_norm"],
              "leaves": [{"hinge": x["hinge_norm"], "tip": x["tip_norm"], "ends": x["ends_norm"], "hand": x.get("hand")} for x in e["facts"]["leaves"]]} for e in placed]
    answers = read_answers(project_dir)
    repeats = {}            # the counted door → its drawings on other sheets (doors_placed.dedupe)
    for e in placed:
        if e["facts"].get("same_as"):
            repeats.setdefault(e["facts"]["same_as"], []).append(e["id"])
    for q in questions:
        if q["id"] in answers:
            q["answer"] = answers[q["id"]]["answer"]
        elif q["kind"] == "plan_only":      # answered when another drawing of the same door was the one asked about
            got = next((answers[r] for r in repeats.get(q["door_id"], []) if r in answers), None)
            if got:
                q["answer"] = got["answer"]
    for q in questions:
        q["pending"] = q.get("answer") in {"Ask the architect", "It is there, I'll mark it"}
    left_out = {q["door_id"] for q in questions if q["kind"] == "plan_only" and str(q.get("answer", "")).startswith("Existing")}
    for q in questions:
        if q["kind"] == "plan_only_many" and str(q.get("answer", "")).startswith("Leave"):
            left_out |= set(q["doors"])
    left_out |= {r for d in list(left_out) for r in repeats.get(d, [])}
    excluded = excluded_marks(project_dir)
    for o in openings:
        o["left_out"] = o["mark"].upper() in excluded
    doors = [dict(d, left_out=d["id"] in left_out or str(d.get("mark") or "").upper() in excluded) for d in doors]
    return {"enabled": bool(placed or doors_placed.enabled()), "reading": reading,
            "coverage": coverage, "spec_coverage": spec_coverage, "openings": openings, "doors": doors, "questions": questions, "sets": sets,
            "found": sum(1 for o in openings if o["sheets"]), "agree": sum(1 for o in openings if o["spec_agrees"]),
            "main_sheets": sorted(main)}
