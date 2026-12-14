"""Free sheet identity for the revisions flow: which sheet number each page carries, read FREE (revisions plan 1.1/1.2,
audit B02, B25, B26).

AGENTS.md lists sheet numbers as free: the open-source app reads them off the title block on the person's computer. The
addenda flow used to call every page "unread" without the Plan Indexer, so 15 re-issued sheets meant 15 pairings by
hand. Here the open-source reader (``os_reading``, verbatim ``frontend/src/lib/os`` through ``os_read_cli.mjs``) reads
the number of each page of a file: the light read (size, title-block number, printed scale) the sheet list already
uses, cached by the file's content. Nothing here reaches the Plan Indexer (its client, its gate or a private reader):
with the Plan Indexer the app keeps its own numbers (``addenda.file_pages``), this module is the free path.

It also answers "does this upload re-issue sheets the project already has?" (``revision_check``) and keeps an
uploaded addendum out of the plan set until it is recorded (``stage`` / ``unstage``: the file's ``staged`` field;
``plan_search.plan_files`` and the canvas sheet list skip a staged file).
"""
from __future__ import annotations

import logging
import re
import threading
from datetime import datetime, timezone
from pathlib import Path

log = logging.getLogger("otp.sheet_identity")
SOURCE = "open_source_reader"


def _entries(record: dict) -> list[dict]:
    return [e for e in (record.get("source_files") or []) if isinstance(e, dict)]


def _pdf(entry: dict) -> bool:
    return entry.get("kind") != "attachment" and str(entry.get("name", "")).lower().endswith(".pdf")


def norm(no) -> str:
    """A sheet number compared as printed, ignoring spaces, dots' neighbours and dashes (A-101 = A101, A1.1 = A1.1)."""
    return re.sub(r"[\s\-_]", "", str(no or "")).upper()


def file_ref(project_dir: Path, entry: dict) -> dict | None:
    """{name, path, sha256} of a project PDF on disk (staged files included)."""
    name = Path(str(entry.get("name") or "")).name
    path = Path(project_dir) / "source" / name
    if not name or not path.exists():
        return None
    sha = str(entry.get("sha256") or "")
    if not re.fullmatch(r"[0-9a-f]{64}", sha):
        import hashlib
        h = hashlib.sha256()
        with open(path, "rb") as fh:
            for chunk in iter(lambda: fh.read(1 << 20), b""):
                h.update(chunk)
        sha = h.hexdigest()
    return {"name": name, "path": str(path), "sha256": sha}


def file_pages(project_dir: Path, entry: dict, *, read: bool = True) -> list[dict] | None:
    """The open-source reader's light read of one file: [{key, page, sheet_number, width_pt, height_pt, has_text}], or
    None when it is not read yet and ``read`` is False (or the reader cannot run on this computer)."""
    ref = file_ref(project_dir, entry)
    if ref is None:
        return None
    try:
        import os_reading
        return os_reading.file_overview(Path(project_dir).name, ref, read=read)
    except Exception:   # noqa: BLE001 - no free read here (no Node): the pages are paired by hand, said on each row
        log.warning("free sheet numbers unavailable for %s", entry.get("name"), exc_info=True)
        return None


def file_numbers(project_dir: Path, entry: dict, *, read: bool = True) -> dict[int, str]:
    """{page: sheet number} for one file, read free."""
    return {int(p.get("page") or 1): str(p["sheet_number"]) for p in file_pages(project_dir, entry, read=read) or []
            if p.get("sheet_number")}


def numbers(project_id: str, record: dict | None = None, names=None, *, read: bool = False) -> dict[str, str]:
    """{sheet key: sheet number} over the project's PDFs (or ``names``), from what the free reader has read; with
    ``read`` the files not read yet are read now (the light read: a few seconds for a set)."""
    import sheet_index
    import store
    record = record if record is not None else (store.get_project(project_id) or {})
    pdir = Path(store.PROJECTS_DIR) / project_id
    want = None if names is None else {Path(str(n)).name for n in names}
    out: dict[str, str] = {}
    for e in _entries(record):
        if not _pdf(e) or (want is not None and e.get("name") not in want):
            continue
        for page, no in file_numbers(pdir, e, read=read).items():
            out[sheet_index.sheet_key(e["name"], page)] = no
    return out


def read_soon(project_id: str, names) -> None:
    """Read the numbers of freshly uploaded files in the background, so the addenda rows, the money rows and the
    re-issue check name real sheet numbers instead of "file p.N" (B02). Free path only: the caller checks."""
    names = [Path(str(n)).name for n in names or [] if str(n).lower().endswith(".pdf")]
    if not names:
        return
    import os
    if os.environ.get("OTP_OS_READ_BACKGROUND", "1") == "0":
        return

    def work():
        try:
            numbers(project_id, names=names, read=True)
        except Exception:   # noqa: BLE001 - labels only; the record reads them again when it needs them
            log.warning("free sheet numbers not read for %s", project_id, exc_info=True)
    threading.Thread(target=work, name=f"sheet-ids-{project_id}", daemon=True).start()


def free_path() -> bool:
    """True when the account has no Plan Indexer: sheet numbers come from the open-source reader. Never raises and never
    asks the Plan Indexer for anything (``plan_reading.allowed`` only reads the account's grant)."""
    try:
        import plan_reading
        return not plan_reading.allowed()
    except Exception:   # noqa: BLE001
        return True


# ── staged files: an addendum waiting to be recorded is not a sheet of the set yet (B25) ─────────────────────────────

def is_staged(entry: dict) -> bool:
    return bool(isinstance(entry, dict) and entry.get("staged"))


def stage(record: dict, names, *, actor: str = "", in_use=()) -> list[str]:
    """Hold these files out of the plan set (sheet list, gallery, header picker, search) until they are recorded as an
    addendum or added as new sheets. Files a record already owns are never staged, nor a base file (one an addendum
    re-issues pages of) or a file in ``in_use`` (it holds takeoffs or markups): hiding those would hide counted work."""
    import addenda
    owners = addenda.owner_of(record)
    base = {str(sid).split("#", 1)[0] for sid, node in addenda.lineage(record).items() if node.get("superseded_by")}
    busy = {Path(str(n)).name for n in in_use or ()}
    want = {Path(str(n)).name for n in names or []}
    done = []
    for e in _entries(record):
        if (e.get("name") in want and _pdf(e) and not owners.get(e["name"]) and e["name"] not in base
                and e["name"] not in busy and not e.get("superseded_by")):
            e["staged"] = {"as": "addendum", "by": actor, "at": datetime.now(timezone.utc).isoformat()}
            done.append(e["name"])
    return done


def unstage(record: dict, names, *, choice: str = "", actor: str = "") -> list[str]:
    """Let these files join the plan set. ``choice`` "sheets" records that the person said "add as new sheets"."""
    want = {Path(str(n)).name for n in names or []}
    done = []
    for e in _entries(record):
        if e.get("name") in want and e.get("staged"):
            e.pop("staged", None)
            if choice:
                e["revision_choice"] = {"choice": choice, "by": actor, "at": datetime.now(timezone.utc).isoformat()}
            done.append(e["name"])
    return done


# ── does an upload re-issue sheets the project already has? (B26, plan 1.2) ─────────────────────────────────────────

def live_numbers(project_dir: Path, record: dict, exclude=(), *, read: bool = True) -> dict[str, list[str]]:
    """{normalised sheet number: [live sheet keys]}: the current sheets of the set (staged files, files in ``exclude``,
    superseded files and pages an addendum already replaced left out)."""
    import addenda
    import sheet_index
    lin = addenda.lineage(record)
    skip = {Path(str(n)).name for n in exclude}
    out: dict[str, list[str]] = {}
    for e in _entries(record):
        if not _pdf(e) or e.get("name") in skip or is_staged(e) or e.get("superseded_by") or e.get("kind") == "spec":
            continue
        for page, no in file_numbers(project_dir, e, read=read).items():
            key = sheet_index.sheet_key(e["name"], page)
            if (lin.get(key) or {}).get("superseded_by"):
                continue
            out.setdefault(norm(no), []).append(key)
    return out


def revision_check(project_id: str, names) -> dict:
    """For each uploaded file: its pages' sheet numbers and which of them a live sheet of the project already carries.
    ``looks_like_revision`` when at least one page re-uses a number. Free (the open-source reader); with the Plan Indexer
    on the numbers are the same printed numbers."""
    import sheet_index
    import store
    record = store.get_project(project_id) or {}
    pdir = Path(store.PROJECTS_DIR) / project_id
    by_name = {e.get("name"): e for e in _entries(record)}
    want = [Path(str(n)).name for n in names or []]
    live = live_numbers(pdir, record, exclude=want)
    if not live:
        # nothing in the project carries a sheet number yet (the first set, a spec-only project): nothing can be
        # re-issued, so the upload is not read at all
        return {"project_id": project_id, "files": [], "pages": 0, "reused": 0, "looks_like_revision": False,
                "source": SOURCE, "no_live_numbers": True}
    files, total, reused = [], 0, 0
    for name in want:
        e = by_name.get(name)
        if e is None or not _pdf(e):
            continue
        pages = file_pages(pdir, e, read=True)
        rows = []
        for p in pages or []:
            page = int(p.get("page") or 1)
            no = p.get("sheet_number") or None
            hit = live.get(norm(no)) if no else None
            rows.append({"sheet_id": sheet_index.sheet_key(name, page), "page": page, "sheet_no": no,
                         "replaces": hit or []})
        n_reused = sum(1 for r in rows if r["replaces"])
        total += len(rows)
        reused += n_reused
        files.append({"name": name, "pages": len(rows), "read": pages is not None, "reused": n_reused,
                      "numbers": [r["sheet_no"] for r in rows if r["replaces"]], "rows": rows,
                      "staged": is_staged(e), "owner": _owner(record, name)})
    return {"project_id": project_id, "files": files, "pages": total, "reused": reused,
            "looks_like_revision": reused > 0, "source": SOURCE}


def _owner(record: dict, name: str) -> str | None:
    import addenda
    return addenda.owner_of(record).get(name)
