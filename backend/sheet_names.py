"""The names a person gave sheets ("Name it" on the canvas, Rename on a Documents card): ONE record, the takeoff canvas
document's `sheet_names` ({sheet key: name}). The plan index's sheet rows, the project record's sheet identities (what
the Assistant, proposals and exports read) and the canvas all take the name from here, so a rename in either place shows
in both (sweep-04: a name given on the canvas never reached the gallery or an export)."""
from __future__ import annotations

import json
import re
from pathlib import Path

import store

MAX_NAME = 200
_CACHE: dict = {}      # path -> (mtime_ns, size, names)


def _path(project_id: str) -> Path:
    return store.PROJECTS_DIR / project_id / "takeoff_canvas" / "annotations.json"


def read(project_id: str) -> dict[str, str]:
    """{sheet key: name}; {} when there is none. Cached on the file's stamp: the summary is read often."""
    if not store.is_safe_id(project_id):
        return {}
    path = _path(project_id)
    try:
        st = path.stat()
    except OSError:
        return {}
    stamp = (st.st_mtime_ns, st.st_size)
    hit = _CACHE.get(str(path))
    if hit and hit[0] == stamp:
        return hit[1]
    try:
        raw = json.loads(path.read_text()).get("sheet_names")
    except (OSError, ValueError, AttributeError):
        raw = None
    names = {str(k): str(v).strip() for k, v in raw.items() if isinstance(v, str) and v.strip()} if isinstance(raw, dict) else {}
    if len(_CACHE) > 64:
        _CACHE.pop(next(iter(_CACHE)))
    _CACHE[str(path)] = (stamp, names)
    return names


def name_of(names: dict[str, str], key: str) -> str:
    key = str(key or "")
    return names.get(key) or names.get(key.removesuffix("#1")) or (names.get(key + "#1") if "#" not in key else "") or ""


def apply_to_rows(project_id: str, rows: list[dict]) -> None:
    """Rows of the plan index: the person's name is the title, the number is not shown beside it (the canvas shows the same
    and only the name), the read values are kept as sheet_no_read / title_read. The number and title the row showed
    before the name (the record's, when it resolved them; else the reader's) are kept as sheet_no_before_name /
    title_before_name: the Documents tab still files the sheet under its discipline by them. Runs after
    plan_index._resolved_identities, which lays the record's identities over the rows without the names."""
    names = read(project_id)
    if not names:
        return
    for row in rows:
        name = name_of(names, row.get("sheet_id"))
        if not name:
            continue
        if row.get("title_note") or (row.get("sheet_no") and not row.get("title")):
            # "Add a title" on a sheet whose title was not read: the person gave the title, the read number stays
            number = row.get("sheet_no") or ""
            row.update(title=name, sheet_label=f"{number} \u2014 {name}" if number else name, named_by_estimator=True,
                       title_added=True, named_from_file=False)
            continue
        row.setdefault("sheet_no_before_name", row.get("sheet_no") or "")
        row.setdefault("title_before_name", row.get("title") or "")
        row.setdefault("sheet_no_read", row.get("sheet_no") or "")
        row.setdefault("title_read", row.get("title") or "")
        row.update(sheet_no="", title=name, sheet_label=name, named_by_estimator=True, named_from_file=False)
        if isinstance(row.get("identity"), dict):   # as apply_to_identities says it: the person named it, no reader's note
            row["identity"] = {**{k: v for k, v in row["identity"].items() if k != "note"}, "basis": "estimator"}


def apply_to_identities(project_id: str, ids: dict) -> dict:
    """The project record's {sheet key: identity} with the person's names laid over (a copy; the cached one is untouched)."""
    names = read(project_id)
    if not names or not ids:
        return ids
    out = dict(ids)
    for key, ident in ids.items():
        name = name_of(names, key)
        if name and not ident.get("title") and ident.get("number"):
            # a title added to a sheet whose title was not read: the read number stays with it
            out[key] = {**ident, "title": name, "label": f"{ident['number']} \u2014 {name}", "title_basis": "estimator",
                        "title_added": True}
        elif name:
            out[key] = {**ident, "number": "", "title": name, "label": name, "note": "", "basis": "estimator"}
    return out


def set_name(project_id: str, sheet_id: str, name: str) -> dict:
    """Give a sheet a name (empty clears it) in the canvas document, under the same locks and the same write as every other
    annotations save. Returns {sheet_id, name, rev}."""
    from fastapi import HTTPException
    import main
    name = re.sub(r"[\x00-\x1f\x7f]+", " ", name or "").strip()
    if len(name) > MAX_NAME:
        raise HTTPException(status_code=400, detail=f"a sheet name is longer than {MAX_NAME} characters")
    sheet_id = str(sheet_id or "").strip()
    if not sheet_id or len(sheet_id) > 400:
        raise HTTPException(status_code=400, detail="sheet_id required")
    import plan_search
    record = store.get_project(project_id) or {}
    known = {f["name"] for f in plan_search.plan_files(record, store.PROJECTS_DIR / project_id / "source")}
    if sheet_id.split("#", 1)[0] not in known:
        raise HTTPException(status_code=404, detail=f"{sheet_id}: no such plan sheet in this project")
    from project_lock import project_write_lock
    with project_write_lock(project_id), main._ANN_LOCK:
        doc = main._read_annotations(project_id)
        names = dict(doc.get("sheet_names") or {})
        if name:
            names[sheet_id] = name
        else:
            names.pop(sheet_id, None)
        if names:
            doc["sheet_names"] = names
        else:
            doc.pop("sheet_names", None)
        rev = main._write_annotations(project_id, doc, server_state=True)
    return {"sheet_id": sheet_id, "name": name, "rev": rev}
