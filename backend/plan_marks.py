"""What was read on each page, as boxes: the gallery draws them over the thumbnails while a set is read and after.

One list per sheet ``[{kind, bbox, label}]``, every bbox in page fractions (x0, y0, x1, y1) of the page as it is shown.
Kinds, in the order a card draws them:

- ``sheet_no``  the title-block sheet number
- ``title``     the drawing title the sheet's role was read from (FIRST FLOOR PLAN, DEMOLITION PLAN NOTES…)
- ``scale``     a printed scale note
- ``schedule``  a schedule or table (its whole region), labelled with its title
- ``legend``    a legend (the area its swatches cover)
- ``room``      a room tag the reader matched to a room
- ``callout``   a detail or section callout pointing at another sheet

Only what a reader actually read: the Plan Indexer's pages and sheet graph once it has returned them, else the free
open-source reader's page text when its full read is cached (sheet numbers and scale notes). Nothing is read here: this
is polled while a set is indexing, so a page with nothing read yet is simply absent (the card shows it as still being
read). Free to ask: it lists what is already on disk for this project.
"""
from __future__ import annotations

import logging
from pathlib import Path

import plan_index
import store

log = logging.getLogger(__name__)

MAX_PER_KIND = 40   # a plan with 400 room tags draws the first 40: the card is a thumbnail, not the reading


def _box(b) -> list[float] | None:
    if not isinstance(b, (list, tuple)) or len(b) != 4:
        return None
    try:
        x0, y0, x1, y1 = (float(v) for v in b)
    except (TypeError, ValueError):
        return None
    x0, x1 = sorted((x0, x1))
    y0, y1 = sorted((y0, y1))
    if not (-0.01 <= x0 and x1 <= 1.01 and -0.01 <= y0 and y1 <= 1.01) or x1 - x0 <= 0 or y1 - y0 <= 0:
        return None   # not page fractions (a reader in px): never drawn off the card
    return [round(max(0.0, x0), 5), round(max(0.0, y0), 5), round(min(1.0, x1), 5), round(min(1.0, y1), 5)]


def _add(out: dict, sheet: str, kind: str, bbox, label: str = "") -> None:
    b = _box(bbox)
    if not sheet or b is None:
        return
    rows = out.setdefault(sheet, [])
    if sum(1 for r in rows if r["kind"] == kind) >= MAX_PER_KIND:
        return
    if any(r["kind"] == kind and r["bbox"] == b for r in rows):
        return
    rows.append({"kind": kind, "bbox": b, "label": str(label or "")[:80]})


def _scale_lines(lines_or_items, out: dict, sheet: str) -> None:
    import scale_labels
    for row in lines_or_items or []:
        if isinstance(row, (list, tuple)) and len(row) >= 5:
            text, bbox = str(row[0] or ""), row[1:5]
        elif isinstance(row, dict):
            text, bbox = str(row.get("text") or row.get("str") or ""), row.get("bbox")
        else:
            continue
        found = scale_labels.scales_in(text)
        if found:
            _add(out, sheet, "scale", bbox, found[0])


def _from_indexer(project_dir: Path, files: list[dict], out: dict) -> set[str]:
    """The Plan Indexer's pages (sheet number box, scale notes) and graph (titles, schedules, rooms, callouts, legends)."""
    read: set[str] = set()
    for f in files:
        pages = plan_index._pages_for(project_dir, f.get("sha256") or "")
        if not pages:
            continue
        for p in pages:
            key = plan_index.sheet_key(f["name"], int(p["page"]))
            read.add(key)
            if p.get("sheet_no"):
                _add(out, key, "sheet_no", p.get("sheet_no_bbox"), p["sheet_no"])
            _scale_lines(p.get("items"), out, key)
    graph = plan_index._graph(project_dir) or {}
    for s in graph.get("sheets") or []:
        ev = s.get("evidence") or {}
        if isinstance(ev, dict) and s.get("key") in read:
            _add(out, s["key"], "title", ev.get("bbox"), ev.get("text") or "")
    for t in graph.get("tables") or []:
        title = (t.get("title") or {}).get("text") if isinstance(t.get("title"), dict) else ""
        _add(out, t.get("sheet") or "", "schedule", t.get("region") or (t.get("title") or {}).get("bbox"),
             title or str(t.get("kind") or "").replace("-", " "))
    for r in graph.get("rooms") or []:
        _add(out, r.get("sheet") or "", "room", r.get("bbox"), " ".join(x for x in (r.get("tag"), r.get("name")) if x))
    for c in graph.get("callouts") or []:
        _add(out, c.get("sheet") or "", "callout", c.get("bbox"),
             "/".join(str(x) for x in (c.get("detail"), c.get("target_sheet")) if x))
    _legends(project_dir, out)
    return read | set(out)


def _legends(project_dir: Path, out: dict) -> None:
    """Each legend's swatches, as one box around them (legends.json.gz, written beside the graph)."""
    try:
        doc = plan_index._read_json(plan_index._index_dir(project_dir) / "legends.json.gz", gz=True) or {}
    except Exception:  # noqa: BLE001 - no legends drawn rather than no boxes at all
        log.debug("plan marks: legends unreadable for %s", project_dir, exc_info=True)
        return
    groups: dict[tuple[str, str], list] = {}
    for f in (doc.get("files") or {}).values():
        for e in (f or {}).get("entries") or []:
            b = _box(e.get("swatch_bbox_norm"))
            if b and e.get("sheet_id"):
                groups.setdefault((e["sheet_id"], e.get("legend_title") or ""), []).append(b)
    for (sheet, title), boxes in groups.items():
        _add(out, sheet, "legend", [min(b[0] for b in boxes), min(b[1] for b in boxes),
                                     max(b[2] for b in boxes), max(b[3] for b in boxes)], title)


def _from_free(project_id: str, files: list[dict], out: dict, skip: set[str]) -> set[str]:
    """The free open-source reader's full read, where it is cached: sheet number and scale-note lines."""
    import os_reading
    read: set[str] = set()
    for f in files:
        pages = os_reading.peek_file_pages(project_id, f["name"], f.get("sha256") or "")
        for p in pages or []:
            key = plan_index.sheet_key(f["name"], int(p.get("page") or 1))
            if key in skip or not p.get("spans") or not p.get("width_px"):
                continue
            read.add(key)
            lines = os_reading._page_lines(p)
            no = str(p.get("sheet_number") or "").strip()
            if no:
                hits = [l for l in lines if l["text"].strip().upper() == no.upper()] or \
                       [l for l in lines if no.upper() in l["text"].upper()]
                if hits:   # the title block is low and to the right: the last such line read
                    best = max(hits, key=lambda l: (l["bbox"][1] + l["bbox"][3]) + (l["bbox"][0] + l["bbox"][2]))
                    _add(out, key, "sheet_no", best["bbox"], no)
            _scale_lines(lines, out, key)
    return read


def live_marks(project_dir: Path, files: list[dict], skip: set[str]) -> dict:
    """The table boxes the Plan Indexer has sent so far in the job's progress (plan_indexer_client.merge_live), per sheet:
    {"live": {sheet_id: [bbox, ...]}, "order": [sheet ids, in the order they arrived]}. [] is a page read with no tables.

    A box is keyed by the file's hash and the 1-based page, as the final result's pages are: the project file with that
    hash (or the split piece this project knows by the service's hash, document_split) and the page give the sheet key
    (plan_index.sheet_key), the same key the final pages map to. A piece the service split that is not split here yet has
    no sheet: left out. Only while the set is being read, and never for a page the indexer's final pages already hold
    (``skip``): those boxes replace the live ones."""
    st = plan_index.state(Path(project_dir))
    tables = st.get("live_tables") if isinstance(st.get("live_tables"), dict) else {}
    if st.get("state") != "indexing" or not tables:
        return {"live": {}, "order": []}
    import document_split
    alias = document_split.aliases(Path(project_dir))
    names: dict[str, str] = {}
    for f in files:
        names.setdefault(f.get("sha256") or "", f["name"])
        if f.get("indexer_sha256"):
            names.setdefault(str(f["indexer_sha256"]), f["name"])
    for theirs, ours in alias.items():
        if ours in names:
            names.setdefault(theirs, names[ours])
    live: dict[str, list] = {}
    order: list[str] = []
    for item in st.get("live_order") or []:
        sha, _, page = str(item).partition(":")
        boxes = (tables.get(sha) or {}).get(page)
        name = names.get(sha)
        if not name or not isinstance(boxes, list) or not page.isdigit():
            continue
        key = plan_index.sheet_key(name, int(page))
        if key in skip or key in live:
            continue
        live[key] = [b for b in (_box(x) for x in boxes) if b is not None]
        order.append(key)
    return {"live": live, "order": order}


def marks(project_id: str) -> dict:
    """{state, sheets: {sheet_id: [{kind, bbox, label}]}, read: [sheet ids read so far], source, live: {sheet_id: [bbox]},
    live_order: [sheet ids]}."""
    project_dir = store.PROJECTS_DIR / project_id
    record = store.get_project(project_id) or {}
    files = [f for f in plan_index.plan_files(project_dir, record) if not f.get("superseded_by")]
    out: dict[str, list] = {}
    read = _from_indexer(project_dir, files, out) if files else set()
    source = "plan_indexer" if read else ""
    free = _from_free(project_id, files, out, read) if files else set()
    if free and not source:
        source = "free"
    st = plan_index.state(project_dir)
    # read_indexer: the pages the Plan Indexer itself has returned. The free reader's lines come back in seconds, so they
    # draw a few boxes early, but they never count as the set being read (the count and the sweep follow the indexer)
    # live: each sheet's table boxes as the Plan Indexer sends them mid-read (the reading screen boxes them as they come)
    now = live_marks(project_dir, files, read) if files else {"live": {}, "order": []}
    return {"state": st.get("state") or "", "source": source, "read": sorted(read | free),
            "read_indexer": sorted(read), "sheets": out, "live": now["live"], "live_order": now["order"]}
