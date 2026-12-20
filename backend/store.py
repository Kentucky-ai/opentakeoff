"""Project store — the shared data spine.

A project is a directory under the workspace: workspace/projects/{id}/ holding
project.json plus (later) source PDFs and versioned guide exports. The versioned
JSON history under each project IS the audit trail; no database.
"""
from __future__ import annotations

import json
import logging
import os
import re
import secrets
import shutil
import threading
from project_lock import project_write_lock
import uuid
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any, Optional

from config import PROJECTS_DIR

# Serializes read-modify-write on project.json. uvicorn runs sync routes in a
# threadpool and background jobs write the same record, so an unguarded
# load→mutate→write would silently drop a concurrent field update (last-writer-wins
# clobber). One process-wide lock is plenty at this scale.
_LOCK = threading.RLock()
log = logging.getLogger("spline.store")


def _now() -> str:
    return datetime.now(timezone.utc).isoformat()


_STAMP_LOCK = threading.Lock()
_LAST_STAMP: datetime | None = None   # the newest write stamp this process has seen or issued


def _parse_stamp(value: Any) -> datetime | None:
    try:
        stamp = datetime.fromisoformat(str(value))
    except (TypeError, ValueError):
        return None
    return stamp if stamp.tzinfo else stamp.replace(tzinfo=timezone.utc)


def _after(previous: Any) -> str:
    """The time to stamp a write: now, but never at or before the newest stamp on this record OR any project in the
    workspace. When the computer's clock is set back (a dead battery, a time sync, a daylight-saving slip) "now" is
    older than work done earlier; stamping it would drop the project being worked on down the "most recently worked
    on first" list. The workspace's newest stamp is read once per process, then kept."""
    global _LAST_STAMP
    with _STAMP_LOCK:
        if _LAST_STAMP is None:
            newest = [_parse_stamp(p.get("updated_at")) for p in list_projects()]
            _LAST_STAMP = max([n for n in newest if n] or [datetime.min.replace(tzinfo=timezone.utc)])
        now = datetime.now(timezone.utc)
        floor = max(_LAST_STAMP, _parse_stamp(previous) or _LAST_STAMP)
        if floor >= now:
            now = floor + timedelta(microseconds=1)
        _LAST_STAMP = now
        return now.isoformat()


def _slugify(name: str) -> str:
    slug = re.sub(r"[^a-z0-9]+", "-", name.lower()).strip("-")
    return slug or "project"


def is_safe_id(project_id: str) -> bool:
    """Guard against path traversal — project ids are slug-<hex> only."""
    return bool(re.fullmatch(r"[a-z0-9][a-z0-9-]{0,80}", project_id or ""))


def _project_file(project_id: str, root: Path | None = None) -> Path:
    return (root or PROJECTS_DIR) / project_id / "project.json"


BACKUP_SUFFIX = ".bak"   # the previous save of a file, kept as a hard link made just before each replace (no copy, no extra disk)
_REPAIR_LOCK = threading.Lock()
_TOLD: set[tuple[str, bool, str, str]] = set()


class ProjectUnreadable(Exception):
    """project.json exists but is not a readable record (a cloud-sync conflict, a disk fault, an editor), and the previous save
    is not usable either. Nothing is deleted or rewritten: the file is left exactly as found for the person to fix."""

    def __init__(self, project_id: str, reason: str = "") -> None:
        self.project_id, self.reason = project_id, reason
        super().__init__(f"project {project_id} cannot be read: {reason}")


def _parse_record(raw: str, kind: type = dict) -> Any:
    data = json.loads(raw)
    if not isinstance(data, kind):
        raise ValueError(f"the file does not hold a JSON {kind.__name__}")
    return data


def _looks_whole(path: Path) -> bool:
    """Cheap: a JSON file that starts with ``{`` and ends with ``}`` (or ``[`` and ``]``) (what a truncated or zero-length file, the shape a
    power loss leaves, is not). A parse of every save would cost milliseconds per megabyte."""
    with open(path, "rb") as handle:
        head = handle.read(64).lstrip()
        handle.seek(0, os.SEEK_END)
        size = handle.tell()
        handle.seek(max(0, size - 64))
        tail = handle.read().rstrip()
    return (head[:1], tail[-1:]) in ((b"{", b"}"), (b"[", b"]"))


def keep_previous_save(path: Path) -> None:
    """Before a replace: the file about to be replaced (valid: it was just read by the caller) becomes <name>.bak.
    A hard link, so it costs nothing and survives the replace (the replace swaps the name, not the old bytes). Best effort,
    never a reason to refuse a save (a file system without links falls back to a copy)."""
    backup = path.with_name(path.name + BACKUP_SUFFIX)
    scratch = path.with_name(path.name + BACKUP_SUFFIX + ".new")
    try:
        if not _looks_whole(path):   # a damaged file is never allowed to replace a good previous save
            kept = path.with_name(f"{path.name}.damaged-{datetime.now(timezone.utc).strftime('%Y%m%dT%H%M%S%f')}")
            os.link(path, kept)
            return
        scratch.unlink(missing_ok=True)
        try:
            os.link(path, scratch)
        except (OSError, NotImplementedError, AttributeError):
            shutil.copy2(path, scratch)
        os.replace(scratch, backup)
    except FileNotFoundError:   # a first write: nothing before it
        scratch.unlink(missing_ok=True)
    except OSError:
        log.warning("could not keep the previous save of %s", path, exc_info=True)
        try:
            scratch.unlink(missing_ok=True)
        except OSError:
            pass


def read_record(path: Path, project_id: str, *, label: str = "project.json", scope: str = "project", kind: type = dict) -> Any:
    """Read a JSON object file of a project (project.json, the takeoff's annotations.json). A damaged file is replaced by the
    previous save (<name>.bak) when that reads, the damaged bytes kept beside it, and the person is told; with no usable
    previous save ``ProjectUnreadable`` says so in words."""
    try:
        return _parse_record(path.read_text(), kind)
    except FileNotFoundError:
        raise
    except (ValueError, UnicodeDecodeError) as damaged:
        reason = str(damaged)
    backup = path.with_name(path.name + BACKUP_SUFFIX)
    with _REPAIR_LOCK:
        try:   # another thread may have repaired it while this one waited
            return _parse_record(path.read_text(), kind)
        except (ValueError, UnicodeDecodeError):
            pass
        try:
            previous = backup.read_bytes()
            record = _parse_record(previous.decode(), kind)
        except (OSError, ValueError):
            _tell_unreadable(project_id, path, restored=False, label=label, scope=scope)
            raise ProjectUnreadable(project_id, reason) from None
        from collab.workspace import atomic_write
        kept = path.with_name(f"{path.name}.damaged-{datetime.now(timezone.utc).strftime('%Y%m%dT%H%M%S%f')}")
        try:
            os.replace(path, kept)
        except OSError:
            kept = None
        atomic_write(path, previous, parents=False)
        log.error("project %s: %s was damaged (%s); restored the previous save%s", project_id, label, reason,
                  f", damaged copy kept as {kept.name}" if kept else "")
        _tell_unreadable(project_id, path, restored=True, label=label, scope=scope)
        return record


def _tell_unreadable(project_id: str, path: Path, *, restored: bool, label: str = "project.json", scope: str = "project") -> None:
    """One notice per project and day: what happened and where the files are. Never raises."""
    try:
        import announcements
        day = datetime.now(timezone.utc).strftime("%Y%m%d")
        if (project_id, restored, day, label) in _TOLD:   # the project list reads every file on every call: say it once
            return
        _TOLD.add((project_id, restored, day, label))
        folder = str(path.parent)
        of = f" of project {project_id}" if scope == "project" else ""
        if restored:
            title, body = ("A project file was repaired" if scope == "project" else f"Saved {label} repaired",
                           f"The saved {label}{of} was damaged. OpenTakeoff restored the save before it, "
                           f"so your last change may need to be made again. The damaged file is kept next to it "
                           f"in {folder} ({path.name}.damaged-...). Your plans were not touched.")
        else:
            title, body = ("A project file cannot be read" if scope == "project" else f"Saved {label} cannot be read",
                           f"The saved {label}{of} is damaged and no earlier save is usable. Nothing was changed or deleted. "
                           f"The file is still in {folder}. If you have a copy of {path.name} from a backup or an export, put "
                           f"it back there." + ("" if scope != "project" else " Otherwise import the plans again into a new project."))
        announcements.add(item_id=f"project-file-{'repaired' if restored else 'unreadable'}-{project_id}-{label}-{day}",
                          title=title, body=body, by="OpenTakeoff")
    except Exception:   # noqa: BLE001 - the notice is a courtesy; the caller's outcome stands
        log.warning("could not post the damaged-project notice for %s", project_id, exc_info=True)


def new_id(name: str) -> str:
    """Stable, human-readable, collision-resistant id: <slug>-<6hex>."""
    return f"{_slugify(name)[:40]}-{uuid.uuid4().hex[:6]}"


# The AI switches a NEW project starts with (2026-09-27: parser and schedule reader
# flipped ON for new projects — docs/closeouts/CLOSEOUT_2026-09-27-parser-default-on.md).
# The parser that sits behind the switch is the three-way union (docs/PARSER_UNION_ROLLOUT.md),
# not the single-model read the 2026-06-25 OFF default was written against, and it still runs
# through the flag check, the 409 large-set confirm and the rolling spend caps. A project
# created before the flip keeps what it stored: main._ai_settings fills a key an older record
# never wrote with the value it had then, not with these.
NEW_PROJECT_AI_SETTINGS: dict[str, bool] = {
    "parser": True, "rfi": True, "risk": True, "scale_read": True,
    "schedule_reader": True, "parse_all_pages": True,   # the WHOLE set is read (2026-10-12)
}


# The estimating rules a NEW project starts with (existing estimates are snapshotted and left
# as they are; the rules apply moving forward). Written in full at creation, so a project made
# under these rules says so on disk; a record WITHOUT the key predates them and reads as the old
# behavior (pipeline.estimating_rules — a read never writes), stamped so once at backend start.
#   recipe_pricing  "retired": a scope item with no build-up is not priced from an assembly recipe;
#   pattern_waste   "decision": a patterned carpet orders its cut plan + 10%, raised as a Decision.
NEW_PROJECT_ESTIMATING_RULES: dict[str, str] = {"recipe_pricing": "retired", "pattern_waste": "decision"}


def create_project(name: str, gc: str = "", market: str = "", bid_due_date: str = "",
                   **extra: Any) -> dict[str, Any]:
    """`extra` fields (owner, takeoff mode, work packages…) land in the same first write, so a
    failure between writes can't leave a project without them."""
    import upload_limits
    with upload_limits.new_project():
        project_id = new_id(name)
        proj_dir = PROJECTS_DIR / project_id
        (proj_dir / "source").mkdir(parents=True, exist_ok=True)
        (proj_dir / "versions").mkdir(parents=True, exist_ok=True)
        record = {
            "id": project_id,
            "name": name,
            "gc": gc,
            "market": market,
            "bid_due_date": bid_due_date,  # ISO date (YYYY-MM-DD) the bid is due — powers the bid board calendar
            "status": "intake",  # intake | parsed | in_review | exported | won
            "created_at": _now(),
            "updated_at": _now(),
            "source_files": [],
            "takeoff_files": [],
            "latest_version": None,
            "modules": {"estimator_guide": {"state": "empty"}},
            # Per-feature AI gating. A NEW project is stamped with the full switch set, so
            # what it starts with is on disk, not inferred later. See main._ai_settings.
            "ai_settings": dict(NEW_PROJECT_AI_SETTINGS),
            # Forward-only estimating rules — see NEW_PROJECT_ESTIMATING_RULES.
            "estimating_rules": {**NEW_PROJECT_ESTIMATING_RULES, "since": _now()[:10], "why": "new project"},
            # Containers (pails, bags, cartons, sticks) round once across the job (#365) — forward only
            # like the rules above: a record without the key predates it and reads "per_line"
            # (pipeline.container_rounding_mode), stamped so once at backend start.
            "container_rounding": "job",
            "container_rounding_why": "new project",
            **extra,
        }
        from collab.config import enabled

        try:
            if enabled():
                from collab.team_gate import team
                write_project = team("store").write_project

                write_project(project_id, record, new=True)
            else:
                _write(project_id, record)
        except BaseException:
            # A first write that fails (a full disk) must not leave an empty project folder behind: the retry would add
            # another, and nothing lists a folder with no project.json.
            if not (proj_dir / "project.json").exists():
                shutil.rmtree(proj_dir, ignore_errors=True)
            raise
        return record


def _write(project_id: str, record: dict[str, Any], *, touch: bool = True, root: Path | None = None) -> None:
    """Persist ``record``. ``touch`` bumps ``updated_at`` — the field the project list sorts by
    ("most recently worked on first"). Pass ``touch=False`` for a SYSTEM write — a startup
    migration/stamp, a freeze of what a record already reads as, a background backfill, a cache
    of machine output, a reminder flag: the record changes on disk but nobody worked on the bid,
    so its place in the list must not move. Incident 2026-09-27: the one-time
    stamp_existing_projects migration bumped every record to the same second and the list came
    out reverse-alphabetical (docs/design/UPDATED_AT_SYSTEM_WRITES.md)."""
    if touch:
        record["updated_at"] = _after(record.get("updated_at"))
    from collab.config import enabled

    if enabled():
        from collab.team_gate import team
        write_project = team("store").write_project

        write_project(project_id, record)
        return
    # Atomic, durable write — temp + fsync + os.replace (+ directory fsync) so neither a crash
    # mid-write nor a power loss after the rename can truncate project.json and lose the
    # audit spine (concurrent edits still last-writer-wins).
    from collab.workspace import atomic_write
    target = _project_file(project_id, root)
    # parents=False: a write racing a delete fails instead of resurrecting the project folder.
    atomic_write(target, json.dumps(record, indent=2).encode(), parents=False, before_replace=keep_previous_save)


IMPORTING = "import_in_progress"   # set while an import is still writing its new project


def finish_import(project_id: str) -> None:
    """The import wrote everything: the project is real. A system write (``updated_at`` stays)."""
    mutate_project(project_id, lambda record: record.pop(IMPORTING, None), touch=False)


def sweep_interrupted_imports() -> list[str]:
    """At start: a project still marked as importing is the half-made leftover of an import the app was
    killed in the middle of (power cut, crash, quit). It holds nothing but a partial copy of a file the person
    still has, and it looks like a finished empty project, so it is removed and the names are returned for the
    notice the person gets. Returns the removed projects' names."""
    gone: list[str] = []
    from collab.config import mode
    if mode() != "files" or not PROJECTS_DIR.exists():   # a Team server keeps its projects in Postgres
        return gone
    for record in list_projects():
        if record.get(IMPORTING) and is_safe_id(str(record.get("id") or "")):
            if delete_project(record["id"]):
                gone.append(str((record.get("imported_from") or {}).get("archive") or record.get("name") or record["id"]))
    return gone


def get_project(project_id: str, *, root: Path | None = None) -> Optional[dict[str, Any]]:
    from collab import workspace
    if workspace.enabled() and is_safe_id(project_id):
        workspace.hydrate((root or PROJECTS_DIR) / project_id)
    if not is_safe_id(project_id):
        return None
    from collab.config import read_enabled

    if read_enabled(project_id):
        from collab.projection import project_record

        return project_record(project_id)
    try:
        return read_record(_project_file(project_id, root), project_id)
    except FileNotFoundError:   # never made, or deleted (perhaps between a check and the read)
        return None


# _ONE_FOLDER: a read-modify-write resolves the projects folder ONCE and writes the file it read. Resolved twice, a
# background pass that read one project's record and resumed after PROJECTS_DIR moved (the tests point it at a new
# folder per test, and nearly every test calls its project "p1") wrote that record over ANOTHER project's file: the next
# test's uploads then de-collided against files it never had ("ADD1-2.pdf", "Bid Set-2.pdf"; integration 2026-11-20).
def update_project(project_id: str, *, touch: bool = True, **fields: Any) -> Optional[dict[str, Any]]:
    """Merge ``fields`` into the record. ``touch=False`` for a system write (see _write)."""
    # Lock the whole read-modify-write so two overlapping callers (e.g. a parse
    # job setting status while a request edits gc_email) can't clobber each other.
    with project_write_lock(project_id), _LOCK:
        root = PROJECTS_DIR   # read and write ONE file: see _ONE_FOLDER
        record = get_project(project_id, root=root)
        if record is None:
            return None
        record.update(fields)
        _write(project_id, record, touch=touch, root=root)
        return record


def mutate_project(project_id: str, fn, *, touch: bool = True) -> Optional[dict[str, Any]]:
    """Read-modify-write under the store lock: ``fn(record)`` mutates the
    freshly read record in place (and may raise to abort — nothing is written
    then). For writers that must see the CURRENT record, not one read before a
    slow step (the addenda routes read PDFs between their read and their write).
    ``touch=False`` for a system write (see _write)."""
    with project_write_lock(project_id), _LOCK:
        root = PROJECTS_DIR   # read and write ONE file: see _ONE_FOLDER
        record = get_project(project_id, root=root)
        if record is None:
            return None
        fn(record)
        _write(project_id, record, touch=touch, root=root)
        return record


def patch_source_pages(project_id: str, counts: dict[tuple[str, str], int]) -> None:
    """Stamp page counts onto matching source_files entries (keyed name+sha),
    under the store lock so a concurrent upload's manifest write is never
    clobbered — this re-reads the record inside the critical section and
    touches ONLY the `pages` field of entries it recognizes. A background backfill on canvas open
    — a system write, so ``updated_at`` does not move."""
    with project_write_lock(project_id), _LOCK:
        root = PROJECTS_DIR   # read and write ONE file: see _ONE_FOLDER
        record = get_project(project_id, root=root)
        if record is None:
            return
        changed = False
        for s in record.get("source_files", []) or []:
            if not isinstance(s, dict) or s.get("pages"):
                continue
            n = counts.get((s.get("name", ""), s.get("sha256", "")))
            if n:
                s["pages"] = n
                changed = True
        if changed:
            _write(project_id, record, touch=False, root=root)


def ensure_share_token(project_id: str) -> Optional[str]:
    """Return the project's unguessable read-only share token, minting and persisting
    one if it doesn't exist yet. The single source of the token for both the GC
    share-link endpoint — one project, one token. Minting the
    token is a system write (``updated_at`` does not move)."""
    with project_write_lock(project_id), _LOCK:
        root = PROJECTS_DIR   # read and write ONE file: see _ONE_FOLDER
        record = get_project(project_id, root=root)
        if record is None:
            return None
        token = record.get("share_token")
        if not token:
            token = secrets.token_urlsafe(16)
            record["share_token"] = token
            _write(project_id, record, touch=False, root=root)
        return token


def delete_project(project_id: str) -> bool:
    """Permanently remove a project directory (model, sources, versions). Irreversible."""
    if not is_safe_id(project_id):
        return False
    from collab.config import enabled

    if enabled():
        from collab.team_gate import team
        purge_project = team("store").purge_project
        import background_jobs
        if background_jobs.local_enabled():
            background_jobs.purge(project_id)
        return purge_project(project_id)
    proj_dir = PROJECTS_DIR / project_id
    # Under the project lock: a writer already inside finishes first, and one that comes
    # after finds no project (store._write never re-creates the folder) instead of racing
    # rmtree, which failed part-way with "directory not empty".
    with project_write_lock(project_id), _LOCK:
        if not proj_dir.exists():
            return False
        _rmtree_settling(proj_dir)
    import background_jobs
    background_jobs.purge(project_id)
    return True


def _rmtree_settling(path) -> None:
    """Remove a project folder even while the plan indexer (a background thread that writes under index/ without the project
    lock) is still finishing: a file it adds mid-removal made rmtree fail with "Directory not empty" and the delete answered
    500. A few more passes remove what it added; a real failure still raises. A file it renames away mid-removal (its
    atomic write's ``state.json.tmp`` becoming ``state.json``) is already gone: that is not a failure (integration
    2026-11-20, e2e/cloud-backup.mjs: delete answered 500 on FileNotFoundError 'state.json.tmp')."""
    import errno
    import time

    def gone_is_fine(function, name, exc):
        if not isinstance(exc, FileNotFoundError):
            raise exc
    for attempt in range(6):
        try:
            shutil.rmtree(path, onexc=gone_is_fine)
            return
        except OSError as e:
            if e.errno != errno.ENOTEMPTY or attempt == 5:
                raise
            time.sleep(0.2 * (attempt + 1))


def find_by_bid(bid_id: Any) -> Optional[dict[str, Any]]:
    """Find an existing project created from a given Bid Board bid id (dedup).
    Matches the primary bid_id OR any GC in a consolidated multi-GC project."""
    target = str(bid_id)
    for r in list_projects():
        b = r.get("bid") or {}
        if str(b.get("bid_id")) == target:
            return r
        for g in (b.get("gcs") or []):
            if str(g.get("bid_id")) == target:
                return r
    return None


def untouched_blank_start(record: dict[str, Any] | None) -> bool:
    """A project New project's blank canvas made (main.create_project, blank_start) that nothing has gone into since: no
    plans or other files, no estimate, still under the placeholder name it was made with. Lists leave it out; opened by
    its id it is an ordinary (empty) project, and its first plan set or a new name makes it a project like any other."""
    if not isinstance(record, dict):
        return False
    start = record.get("blank_start")
    if not isinstance(start, dict):
        return False
    if record.get("source_files") or record.get("takeoff_files") or record.get("latest_version"):
        return False
    return (record.get("name") or "").strip() == (start.get("name") or "").strip()


def list_projects() -> list[dict[str, Any]]:
    from collab.config import mode

    if mode() == "postgres":
        from collab.projection import project_records

        return sorted(project_records(), key=lambda record: record.get("updated_at", ""), reverse=True)
    if not PROJECTS_DIR.exists():
        return []
    out: list[dict[str, Any]] = []
    for child in PROJECTS_DIR.iterdir():
        try:
            out.append(read_record(child / "project.json", child.name))
        except (FileNotFoundError, NotADirectoryError):
            continue   # not a project, or deleted while the list was being read
        except ProjectUnreadable:
            continue   # left as found and a notice says so (never silently dropped: read_record posted it)
    out.sort(key=lambda r: r.get("updated_at", ""), reverse=True)
    return out


def unreadable_projects() -> list[dict[str, Any]]:
    """Projects whose project.json cannot be read and has no usable previous save: ``[{id, name, folder, reason}]`` for the
    project list's "can't be opened" rows. ``name`` is lifted from the damaged text when it still shows one, else the folder
    name. Files are never changed here (a readable-after-restore project is restored by the read and not listed)."""
    from collab.config import mode
    found: list[dict[str, Any]] = []
    if mode() != "files" or not PROJECTS_DIR.exists():
        return found
    for child in sorted(PROJECTS_DIR.iterdir()):
        path = child / "project.json"
        try:
            read_record(path, child.name)
        except (FileNotFoundError, NotADirectoryError):
            continue
        except ProjectUnreadable as exc:
            name = child.name
            try:
                match = re.search(r'"name"\s*:\s*"((?:[^"\\]|\\.){1,200})"', path.read_text(errors="replace")[:20000])
                if match:
                    name = json.loads(f'"{match.group(1)}"')
            except (OSError, ValueError):
                pass
            found.append({"id": child.name, "name": name, "folder": str(child), "reason": exc.reason[:200]})
        except OSError:
            continue
    return found


UNREFERENCED_DIR = "_unreferenced"


def _strings_in(value: Any):
    if isinstance(value, str):
        yield value
    elif isinstance(value, dict):
        for item in value.values():
            yield from _strings_in(item)
    elif isinstance(value, (list, tuple)):
        for item in value:
            yield from _strings_in(item)


def sweep_unreferenced_sources(min_age_s: float = 3600.0) -> list[tuple[str, str]]:
    """At start: a file in a project's ``source/`` folder that no source record names, and that is older than ``min_age_s``, is
    what an upload left when the app died between copying the file in and saving the record (wasted disk, never listed). It is
    moved to ``source/_unreferenced/`` and never deleted. Only plain top-level files are looked at: folders (``.chunks``,
    ``.removed``, ``.split-originals``, a DWG's originals) and dot-files belong to features that manage them, and a project
    whose record cannot be read, or that is still marked as importing, is skipped. Returns ``[(project_id, file name)]``."""
    from collab.config import mode
    moved: list[tuple[str, str]] = []
    if mode() != "files" or not PROJECTS_DIR.exists():
        return moved
    cutoff = datetime.now(timezone.utc).timestamp() - min_age_s
    for child in PROJECTS_DIR.iterdir():
        source = child / "source"
        try:
            if not source.is_dir():
                continue
            record = read_record(child / "project.json", child.name)
        except (OSError, ProjectUnreadable):
            continue
        if record.get(IMPORTING):
            continue
        named = set(_strings_in(record.get("source_files") or []))
        named |= {Path(n).name for n in named}
        for entry in source.iterdir():
            try:
                if (entry.name.startswith(".") or entry.name == UNREFERENCED_DIR or entry.name in named
                        or not entry.is_file() or entry.is_symlink() or entry.stat().st_mtime > cutoff):
                    continue
                aside = source / UNREFERENCED_DIR
                aside.mkdir(exist_ok=True)
                target, n = aside / entry.name, 2
                while target.exists():
                    target = aside / f"{entry.stem}-{n}{entry.suffix}"
                    n += 1
                entry.replace(target)
                moved.append((child.name, entry.name))
            except OSError:
                log.warning("could not set aside %s", entry, exc_info=True)
    if moved:
        log.warning("moved %d unreferenced source file(s) to source/%s/: %s", len(moved), UNREFERENCED_DIR,
                    ", ".join(f"{pid}/{name}" for pid, name in moved[:10]))
    return moved
