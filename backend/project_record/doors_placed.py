"""Doors drawn on the plan sheets, as the Plan Indexer's result stored them (2026-11-01, doors lane).

The Plan Indexer reads each plan sheet's door swings, decides which sheets are counted (floor plans) and which only
repeat a door (overall and enlarged plans), and returns them as ``door_placed:<sheet>:<n>`` record entities plus the
per-sheet reads (drawings.doors). This module only reads that stored result back: the per-sheet cache, the door rows a
plan sheet carries, and whether the record is behind the published read. Nothing here reads a drawing.

Off unless OTP_RECORD_DOORS=on, so a record built with the flag off is what it was before."""
from __future__ import annotations

import json
import os
import threading
import time

import platform_compat
from pathlib import Path

SUITE_VERSION = "2026-11-05.2"  # background specification cache and explicit coverage
READER_VERSION = 4   # 2: door_reader accuracy and speed (coarse and clipped swings, leafless doors, sheet scale); 3: dashed leaves, stalls, pairs;
BACKGROUND_STALE_S = 3600


def enabled() -> bool:
    return os.environ.get("OTP_RECORD_DOORS", "off") == "on"


def cache_path(project_dir: Path, sha: str) -> Path:
    return Path(project_dir) / "index" / "door_reader" / f"{sha}.v{READER_VERSION}.json"


def cached_read(project_dir, sheet_key: str) -> dict | None:
    """The indexed read of one sheet, or None: flag off, a project indexed before this stage, a page not read. No PDF is opened."""
    if not enabled():
        return None
    name, _, page = str(sheet_key).partition("#")
    number = int(page) if page.isdigit() else 1
    for path in sorted((Path(project_dir) / "index" / "door_reader").glob(f"*.v{READER_VERSION}.json")):
        try:
            doc = json.loads(path.read_text())
        except (OSError, ValueError):
            continue
        if doc.get("name") == name and doc.get("version") == READER_VERSION:
            read = (doc.get("pages") or {}).get(str(number))
            if read and read.get("fpp") and "doors" in read:
                return read
    return None


def _opening_norm(leaves: list, read: dict) -> list | None:
    """The door's opening box: each leaf's hinge to its closed end (the arc end away from the open leaf's tip), padded
    half a foot either side. None when the read does not say which end is closed."""
    import doors_windows_takeoff as dwt
    pts = []
    for lf in leaves:
        tip, ends = lf.get("tip_norm"), lf.get("ends_norm") or []
        if not (lf.get("hinge_norm") and tip and len(ends) >= 2):
            return None
        closed = max(ends[:2], key=lambda e: (e[0] - tip[0]) ** 2 + (e[1] - tip[1]) ** 2)
        pts += [lf["hinge_norm"], closed]
    fpp, pp = read.get("fpp"), read.get("page_pt") or ()
    if not (fpp and len(pp) == 2 and pp[0] and pp[1]):
        return None
    return dwt.opening_box(pts, dwt.OPENING_HALF_FT / fpp / pp[0], dwt.OPENING_HALF_FT / fpp / pp[1])


def plan_door_rows(read: dict) -> list[dict]:
    """A sheet's doors in the shape door_swings.doors gives the takeoff, positions already in page fractions."""
    rows = []
    for d in read["doors"]:
        hinges = [x["hinge_norm"] for x in d["leaves"]]
        at = [sum(h[0] for h in hinges) / len(hinges), sum(h[1] for h in hinges) / len(hinges)]
        row = {"at_norm": at, "at": at, "leaves": len(d["leaves"]), "width_in": d["leaves"][0]["width_in"], "tag": d.get("tag"), "kind": "swing",
               "hand": "pair" if len(d["leaves"]) == 2 else d["leaves"][0]["hand"]}
        box = _opening_norm(d["leaves"], read)
        if box:
            row["opening_norm"] = box
        rows.append(row)
    rows += [{"at_norm": s["at_norm"], "at": s["at_norm"], "leaves": 1, "width_in": s["width_in"], "tag": s.get("tag"), "kind": "sliding"} for s in read.get("sliders") or []]
    return rows


def _atomic_json(path: Path, value, compact: bool = False) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_name(f".{path.name}.{os.getpid()}.{threading.get_ident()}.tmp")
    tmp.write_text(json.dumps(value, separators=(",", ":")) if compact else json.dumps(value))
    os.replace(tmp, path)


def _work_dir(project_dir) -> Path:
    return Path(project_dir) / "index" / "door_reader"


# ── the background read ─────────────────────────────────────────────────────
# The record is written only by the server (storage.build, under its lock). The background process writes only the door cache and, when a
# batch of pages has landed, index/door_reader/published.json; that file is part of the record's key (storage.current_key), so the server's
# own next read rebuilds the plans part with the doors in it. A second process writing the record would race the server (last writer wins).

def published(project_dir):
    """The door cache's published state, for the record's key: it changes when the background read has added pages. None before any."""
    try:
        got = json.loads((_work_dir(project_dir) / "published.json").read_text())
        return str(got.get("at")) if isinstance(got, dict) and got.get("at") else None
    except (OSError, ValueError):
        return None


def record_behind(record, project_dir) -> bool:
    """The record was built before the door cache's latest published pages; the server's next read rebuilds its plans part."""
    if not enabled() or not record:
        return False
    sources = (record.get("key") or {}).get("sources") or {}
    return sources.get("doors") != published(project_dir) or sources.get("door_reader") != SUITE_VERSION


def _boot_id() -> str:
    try:
        return Path("/proc/sys/kernel/random/boot_id").read_text().strip()
    except OSError:
        return ""


def _proc_start(pid: int):
    """(state, start time in clock ticks since boot) of a Linux process; None when it does not exist; "" when there is no /proc."""
    try:
        stat = Path(f"/proc/{int(pid)}/stat").read_text()
    except FileNotFoundError:
        return None if Path("/proc/self/stat").exists() else ""
    except OSError:
        return ""
    fields = stat[stat.rindex(")") + 2:].split()
    return fields[0], fields[19]


def _alive(info: dict) -> bool:
    """The process the marker names is still running: same boot, the same process (a reused pid has another start time), not a zombie."""
    pid = int(info.get("pid") or 0)
    if pid <= 0:
        return False
    boot = _boot_id()
    if info.get("boot") and boot and info["boot"] != boot:
        return False                                    # the machine restarted since
    got = _proc_start(pid)
    if got is None:
        return False
    if got:
        state, start = got
        return state not in ("Z", "X", "x") and (not info.get("start") or str(info["start"]) == start)
    if not platform_compat.pid_alive(pid):              # no /proc (macOS: signal 0; Windows: psutil), capped by the age rule
        return False
    return time.time() - float(info.get("at") or 0) < BACKGROUND_STALE_S


def reading(project_dir) -> bool:
    """The background read is running: the process its marker names is alive. A marker naming no process (an old one) goes by its age."""
    marker = _work_dir(project_dir) / "running"
    try:
        text = marker.read_text()
    except OSError:
        return False
    try:
        info = json.loads(text)
    except ValueError:
        info = None
    if not isinstance(info, dict) or not info.get("pid"):
        try:
            return time.time() - marker.stat().st_mtime < BACKGROUND_STALE_S
        except OSError:
            return False
    return _alive(info)


