"""Whole-workspace export: one zip a hosted company downloads so nothing is lost when hosting ends.

GET /api/workspace/export (company admin or the owner seat) and ``scripts/workspace_export.py``
(operators: a tenant's live workspace, a workspace directory, or a restic snapshot) run the same
code, and ``scripts/workspace_import.py`` opens the zip as a fresh files-mode workspace.

The zip:

    workspace/<path>          every kept workspace file at its workspace-relative path
    manifest.json             schema ``opentakeoff.workspace_export.v1``: app commit, created, project /
                              file / byte counts, sha256 + size per file, what was excluded and why,
                              and which files had fields redacted
    README.txt                what this is and how to open it

How a consistent snapshot is taken without holding the whole workspace in memory:

1. Under every project write lock (sorted, the documented order: project locks, then main._ANN_LOCK,
   then store._LOCK) the Postgres collaboration documents are projected back to files with the existing
   ``collab.team.store.export_project``. In replica mode the shared documents, R2 files (materialised and
   checksum-verified by ``collab.workspace``) and event streams are written into the snapshot from one
   repeatable-read transaction, and in any database mode the collaboration tables are written as JSON
   lines under ``database_export/`` from that same transaction.
2. Still under the locks, every kept file is HARD-LINKED into a private staging folder inside the
   workspace (same filesystem) and its size recorded. Workspace JSON is replaced by atomic rename, so
   the link keeps the exact version seen under the lock; append-only logs are read only up to the
   recorded size; SQLite databases are copied with SQLite's online backup API. A filesystem without
   hard links falls back to a copy. Locks are then released: writers wait seconds, not for the
   download.
3. The zip is streamed from the staging folder in 1 MiB pieces (ZIP64, data descriptors, no seeking),
   hashing each file as it goes; the manifest is the last entry. The staging folder is removed when
   the stream ends or the client disconnects.

Never exported (and listed in the manifest's ``excluded``): credentials and anything holding keys or
tokens, session data, billing records, the AI call log, caches, lock and temp files, the workspace's
own git history (its objects contain every secret ever committed), and the raw database dump.
"""
from __future__ import annotations

import base64
import datetime as _dt
import decimal
import fnmatch
import hashlib
import json
import os
import re
import shutil
import sqlite3
import stat
import sys
import threading
import unicodedata
import uuid
import zipfile
from contextlib import ExitStack, nullcontext
from dataclasses import dataclass, field
from pathlib import Path, PurePosixPath, PureWindowsPath
from typing import Iterator

SCHEMA = "opentakeoff.workspace_export.v1"
ROOT = "workspace/"
MANIFEST = "manifest.json"
README = "README.txt"
STAGING_DIR = ".export-staging"
DATABASE_DIR = "database_export"
CHUNK = 1 << 20

# Workspace-relative directories never exported, at any depth when the name alone is listed.
EXCLUDED_DIRS = {
    "secrets": "credentials: encrypted provider keys and mailbox tokens",
    ".r2-cache": "cache of shared-storage objects (each file is exported at its real path instead)",
    ".git": "workspace version history; its objects contain every file ever committed, secrets included",
    STAGING_DIR: "a workspace export in progress",
    "__pycache__": "cache",
    ".cache": "cache",
    "cloud_backup": "Cloud Backup's working files: the zip being uploaded and its upload state (the backup itself is the zip)",
    "restore_staging": "a backup being restored (a copy of a file the person still has; removed after six hours)",
    "import_staging": "uploads staged for an import that was never finished (removed after six hours; each is a copy of a file the person still has)",
}
# Workspace-relative files never exported.
EXCLUDED_FILES = {
    "folder_backup.json": "backup destination and approval on this host",
    "agent_tokens.json": "agent access tokens",
    "revoked_sessions.json": "session data",
    "billing.sqlite3": "billing records and payment-provider identifiers",
    "ai_calls.jsonl": "AI call log (provider usage records)",
    "sandbox.sqlite3": "public demo visitor sessions",
    "clerk_names.json": "sign-in provider cache",
    "agent_v2/dbos.sqlite3": "background job queue runtime state",
    ".floor_model.sqlite3": "cache",
    ".parse_admission.sqlite3": "runtime admission state",
    ".background_jobs.sqlite3": "background job queue runtime state",
    ".postgres-backup.dump": "raw database dump for restic (the database is exported as files and JSON lines)",
    ".backup_status.json": "backup bookkeeping for this host",
    ".restored_from.json": "backup bookkeeping for this host",
    ".database-restored.json": "backup bookkeeping for this host",
}
# File-name patterns never exported, at any depth.
EXCLUDED_PATTERNS = (
    ("*.lock", "lock file"), ("*.tmp", "temporary file"), ("*.part", "partial upload"),
    ("*-wal", "SQLite write-ahead log (its database is exported whole)"),
    ("*-shm", "SQLite shared memory"), ("*-journal", "SQLite journal"),
    ("*.enc", "encrypted credential"), (".env", "environment file (may hold keys)"), (".env.*", "environment file (may hold keys)"),
    ("*.pem", "key material"), ("*.key", "key material"), (".pg-dump-*", "temporary database dump"),
    ("lock", "lock file"), ("_assembled", "upload in progress"),
)
# Collaboration tables never exported: credentials, sessions, rate limits, idempotency receipts,
# ephemeral locks and the runtime job queue. workspace_* tables become files.
EXCLUDED_TABLES = {
    "revoked_sessions": "session data", "login_failures": "sign-in attempt records", "turn_tokens": "tokens",
    "agent_rate_limits": "runtime rate limits", "http_operation_receipts": "request idempotency receipts",
    "locks": "ephemeral edit locks", "sheet_locks": "ephemeral edit locks", "jobs": "runtime job queue",
    "job_checkpoints": "runtime job queue", "workspace_documents": "exported as files",
    "workspace_files": "exported as files", "workspace_events": "exported as files",
    "schema_migrations": "database bookkeeping",
}
_SENSITIVE_TABLE = re.compile(r"token|session|secret|password|credential|login|api_key")
# Matches the pattern above but holds company work, not credentials (workflow-teaching recordings).
KEPT_TABLES = {"teaching_sessions"}
# Fields removed from kept files: {workspace path: {field: reason}}. Rows are JSON lists of objects.
REDACTED_FIELDS = {"otp_users.json": {"pw": "password hash"}}
# Already-compressed formats are stored, not deflated again.
_STORED = {".pdf", ".png", ".jpg", ".jpeg", ".gif", ".webp", ".zip", ".otk", ".gz", ".xz", ".zst",
           ".br", ".7z", ".mp3", ".mp4", ".m4a", ".mov", ".heic", ".docx", ".xlsx", ".pptx", ".woff2"}
_SQLITE_SUFFIXES = {".sqlite3", ".sqlite", ".db"}


class ExportError(RuntimeError):
    """An export could not be produced; the message is safe to show (no paths outside the workspace, no secrets)."""


class ExportBusy(ExportError):
    pass


_BUSY = threading.Lock()


def _unsafe_member_path(name: str) -> bool:
    path = PurePosixPath(name)
    unsafe = (not path.parts or name != path.as_posix() or path.is_absolute() or "\\" in name
              or ".." in path.parts or bool(PureWindowsPath(name).drive))
    if os.name == "nt":
        unsafe = unsafe or ":" in name or any(PureWindowsPath(part).is_reserved() for part in path.parts)
    return unsafe


def _normalized_parts(relative: str) -> list[str]:
    # Apply the same reserved names on case-insensitive and case-sensitive filesystems.
    parts = [part.split(":", 1)[0].rstrip(" .") for part in PurePosixPath(relative.casefold()).parts]
    # HFS ignores certain formatting characters when it compares names. Windows
    # also accepts short aliases for repository control paths.
    return ["".join(c for c in part if unicodedata.category(c) != "Cf" and not "\ufe00" <= c <= "\ufe0f") for part in parts]


def excluded_reason(relative: str, *, is_dir: bool = False) -> str | None:
    """Why this workspace-relative path is never exported, or None when it is kept."""
    if _unsafe_member_path(relative):
        return "unsafe archive path"
    original = relative
    parts = _normalized_parts(relative)
    relative = "/".join(parts)
    path = PurePosixPath(relative)
    if parts and parts[0] == "otp_users.json" and original != "otp_users.json":
        return "noncanonical seat file cannot be redacted safely"
    for part in parts:
        if part in EXCLUDED_DIRS:
            return EXCLUDED_DIRS[part]
        if part in {".gitattributes", ".gitmodules"} or re.fullmatch(r"(?:git|gitatt|gitmod)~[0-9]+", part):
            return "reserved repository metadata or filesystem alias"
    if is_dir:
        return None
    if relative in EXCLUDED_FILES:
        return EXCLUDED_FILES[relative]
    for suffix in ("-wal", "-shm", "-journal"):
        if relative.endswith(suffix) and relative[: -len(suffix)] in EXCLUDED_FILES:
            return EXCLUDED_FILES[relative[: -len(suffix)]]
    for pattern, reason in EXCLUDED_PATTERNS:
        if fnmatch.fnmatchcase(path.name, pattern):
            return reason
    return None


def table_excluded_reason(table: str) -> str | None:
    if table in EXCLUDED_TABLES:
        return EXCLUDED_TABLES[table]
    if table not in KEPT_TABLES and _SENSITIVE_TABLE.search(table):
        return "may hold credentials or session data"
    return None


def app_commit() -> str:
    for variable in ("OTP_DEPLOYED_COMMIT", "RAILWAY_GIT_COMMIT_SHA"):
        value = os.environ.get(variable, "")
        if re.fullmatch(r"[0-9a-f]{40}", value):
            return value
    backend = Path(__file__).resolve().parent
    try:
        value = (backend / "DEPLOYED_COMMIT").read_text().strip()
        if value:
            return value
    except OSError:
        pass
    try:
        import subprocess
        out = subprocess.run(["git", "rev-parse", "HEAD"], cwd=backend, capture_output=True, text=True, timeout=5)
        return out.stdout.strip() if out.returncode == 0 else ""
    except (OSError, ValueError):
        return ""


def _storage_mode() -> tuple[str, bool]:
    try:
        from collab import config as collab_config, workspace
        return collab_config.mode(), workspace.enabled()
    except ModuleNotFoundError:   # a files-only install without the database driver
        return "files", False


# ── snapshot ──────────────────────────────────────────────────────────────────────────

@dataclass
class _Entry:
    source: Path | None      # staged file (hard link or copy)
    size: int                # bytes to read from source
    data: bytes | None = None   # small rewritten content (redactions), used instead of source
    mtime: float = 0.0


@dataclass
class Snapshot:
    """A staged, consistent copy of the workspace, ready to stream. ``close()`` removes it."""
    root: Path
    staging: Path | None
    entries: dict[str, _Entry] = field(default_factory=dict)
    excluded: list[dict] = field(default_factory=list)
    redacted: list[dict] = field(default_factory=list)
    info: dict = field(default_factory=dict)
    _release: object = None
    _closed: bool = False

    @property
    def file_count(self) -> int:
        return len(self.entries)

    @property
    def byte_count(self) -> int:
        return sum(len(e.data) if e.data is not None else e.size for e in self.entries.values())

    @property
    def project_count(self) -> int:
        ids = {PurePosixPath(p).parts[1] for p in self.entries if p.startswith("projects/") and len(PurePosixPath(p).parts) > 2}
        return len(ids)

    def close(self) -> None:
        if self._closed:
            return
        self._closed = True
        try:
            if self.staging is not None:
                shutil.rmtree(self.staging, ignore_errors=True)
                parent = self.staging.parent
                if parent.name == STAGING_DIR:
                    try:
                        parent.rmdir()   # only when no other export is staged there
                    except OSError:
                        pass
        finally:
            release, self._release = self._release, None
            if release:
                release()


def _staged_path(snapshot: Snapshot, relative: str) -> Path:
    target = snapshot.staging / "files" / relative
    target.parent.mkdir(parents=True, exist_ok=True)
    return target


def _is_sqlite(path: Path) -> bool:
    if path.suffix.lower() not in _SQLITE_SUFFIXES:
        return False
    try:
        with path.open("rb") as handle:
            return handle.read(16) == b"SQLite format 3\x00"
    except OSError:
        return False


def _stage_file(snapshot: Snapshot, relative: str, source: Path) -> None:
    info = source.stat()
    target = _staged_path(snapshot, relative)
    if _is_sqlite(source):
        # An online backup sees one committed state, including pages still in the WAL.
        reader = sqlite3.connect(f"file:{source}?mode=ro", uri=True, timeout=30)
        writer = sqlite3.connect(target)
        try:
            reader.backup(writer)
        finally:
            writer.close()
            reader.close()
        snapshot.entries[relative] = _Entry(target, target.stat().st_size, mtime=info.st_mtime)
        return
    try:
        os.link(source, target)
    except OSError:
        # No hard links here (another filesystem, or not permitted): copy the bytes seen now.
        with source.open("rb") as src, target.open("wb") as dst:
            remaining = info.st_size
            while remaining > 0:
                chunk = src.read(min(CHUNK, remaining))
                if not chunk:
                    break
                dst.write(chunk)
                remaining -= len(chunk)
    snapshot.entries[relative] = _Entry(target, info.st_size, mtime=info.st_mtime)


def _count_files(directory: Path) -> int:
    total = 0
    for _, _, names in os.walk(directory):
        total += len(names)
    return total


def _snapshot_tree(snapshot: Snapshot) -> None:
    root = snapshot.root
    for directory, dirnames, filenames in os.walk(root):
        here = Path(directory)
        relative_dir = here.relative_to(root)
        kept = []
        for name in sorted(dirnames):
            relative = (relative_dir / name).as_posix()
            child = here / name
            reason = excluded_reason(relative, is_dir=True)
            if child.is_symlink():
                snapshot.excluded.append({"path": relative + "/", "reason": "symbolic link (not followed)"})
            elif reason:
                if name != STAGING_DIR:
                    snapshot.excluded.append({"path": relative + "/", "reason": reason, "files": _count_files(child)})
            else:
                kept.append(name)
        dirnames[:] = kept
        for name in sorted(filenames):
            relative = (relative_dir / name).as_posix()
            source = here / name
            reason = excluded_reason(relative)
            if reason:
                snapshot.excluded.append({"path": relative, "reason": reason})
                continue
            try:
                mode = source.lstat().st_mode
            except FileNotFoundError:
                continue   # removed while walking (a temp file); the locks cover workspace documents
            if stat.S_ISLNK(mode) or not stat.S_ISREG(mode):
                snapshot.excluded.append({"path": relative, "reason": "not a regular file"})
                continue
            try:
                _stage_file(snapshot, relative, source)
            except FileNotFoundError:
                continue


def _json_default(value):
    if isinstance(value, (_dt.datetime, _dt.date, _dt.time)):
        return value.isoformat()
    if isinstance(value, decimal.Decimal):
        return str(value)
    if isinstance(value, uuid.UUID):
        return str(value)
    if isinstance(value, (bytes, bytearray, memoryview)):
        return {"base64": base64.b64encode(bytes(value)).decode()}
    if isinstance(value, (set, frozenset)):
        return sorted(value)
    return str(value)


def _snapshot_database(snapshot: Snapshot, replica: bool) -> None:
    """Shared documents/files/events (replica mode) and the collaboration tables, from one
    repeatable-read transaction so they agree with each other."""
    import psycopg
    from psycopg import sql
    from psycopg.rows import dict_row

    with psycopg.connect(os.environ["DATABASE_URL"], row_factory=dict_row) as conn:
        conn.execute("set transaction isolation level repeatable read read only")
        if replica:
            _overlay_replica(snapshot, conn)
        tables = [row["name"] for row in conn.execute(
            "select table_name as name from information_schema.tables where table_schema = current_schema() "
            "and table_type = 'BASE TABLE' order by table_name").fetchall()]
        written = []
        for table in tables:
            reason = table_excluded_reason(table)
            if reason:
                snapshot.excluded.append({"path": f"{DATABASE_DIR}/{table}.jsonl", "reason": reason, "kind": "database_table"})
                continue
            relative = f"{DATABASE_DIR}/{table}.jsonl"
            target = _staged_path(snapshot, relative)
            rows = 0
            with conn.cursor(name=f"export_{uuid.uuid4().hex[:12]}") as cursor, target.open("w", encoding="utf-8") as out:
                cursor.itersize = 2000
                cursor.execute(sql.SQL("select * from {}").format(sql.Identifier(table)))
                for row in cursor:
                    out.write(json.dumps(row, default=_json_default, ensure_ascii=False, sort_keys=True))
                    out.write("\n")
                    rows += 1
            snapshot.entries[relative] = _Entry(target, target.stat().st_size)
            written.append({"table": table, "rows": rows})
        snapshot.info["database_tables"] = written


def _overlay_replica(snapshot: Snapshot, conn) -> None:
    """Replica mode keeps shared state in Postgres and R2, not on this server's disk: the database
    copy of each path wins over whatever local file happens to be there."""
    from collab import workspace

    with conn.cursor(name="export_documents") as cursor:
        cursor.itersize = 500
        cursor.execute("select path, data from workspace_documents order by path")
        for row in cursor:
            relative = row["path"]
            reason = excluded_reason(relative)
            if reason:
                snapshot.entries.pop(relative, None)
                snapshot.excluded.append({"path": relative, "reason": reason})
                continue
            target = _staged_path(snapshot, relative)
            target.unlink(missing_ok=True)
            target.write_bytes(json.dumps(row["data"], ensure_ascii=False).encode())
            snapshot.entries[relative] = _Entry(target, target.stat().st_size)
    current, out = None, None
    try:
        with conn.cursor(name="export_events") as cursor:
            cursor.itersize = 2000
            cursor.execute("select path, data from workspace_events order by path, id")
            for row in cursor:
                relative = row["path"]
                if relative != current:
                    if out:
                        out.close()
                        snapshot.entries[current] = _Entry(_staged_path(snapshot, current), _staged_path(snapshot, current).stat().st_size)
                    current, out = relative, None
                    reason = excluded_reason(relative)
                    if reason:
                        snapshot.entries.pop(relative, None)
                        snapshot.excluded.append({"path": relative, "reason": reason})
                        continue
                    target = _staged_path(snapshot, relative)
                    target.unlink(missing_ok=True)
                    out = target.open("w", encoding="utf-8")
                if out:
                    out.write(json.dumps(row["data"]) + "\n")
    finally:
        if out:
            out.close()
            snapshot.entries[current] = _Entry(_staged_path(snapshot, current), _staged_path(snapshot, current).stat().st_size)
    r2 = 0
    with conn.cursor(name="export_files") as cursor:
        cursor.itersize = 500
        cursor.execute("select path, object_key, sha256, bytes from workspace_files order by path")
        for row in cursor:
            relative = row["path"]
            reason = excluded_reason(relative)
            if reason:
                snapshot.entries.pop(relative, None)
                snapshot.excluded.append({"path": relative, "reason": reason})
                continue
            cached = workspace._materialize_row(row)   # downloads once, verifies size + sha256
            target = _staged_path(snapshot, relative)
            target.unlink(missing_ok=True)
            try:
                os.link(cached, target)
            except OSError:
                shutil.copyfile(cached, target)
            snapshot.entries[relative] = _Entry(target, row["bytes"])
            r2 += 1
    snapshot.info["r2_files"] = r2


def _apply_redactions(snapshot: Snapshot) -> None:
    for relative, fields in REDACTED_FIELDS.items():
        entry = snapshot.entries.get(relative)
        if entry is None:
            continue
        try:
            with entry.source.open("rb") as handle:
                rows = json.loads(handle.read(entry.size))
        except (OSError, ValueError):
            snapshot.entries.pop(relative)
            snapshot.excluded.append({"path": relative, "reason": "unreadable file that would hold " + ", ".join(fields.values())})
            continue
        removed = set()
        for row in rows if isinstance(rows, list) else [rows]:
            if isinstance(row, dict):
                for name in fields:
                    if name in row:
                        row.pop(name)
                        removed.add(name)
        entry.data = json.dumps(rows, indent=2, ensure_ascii=False).encode()
        snapshot.redacted.append({"path": relative, "removed_fields": sorted(removed),
                                  "reason": "; ".join(fields[name] for name in sorted(fields))})


def _project_ids(root: Path, database: bool) -> list[str]:
    import store

    if database:
        # project_write_lock is a Postgres row lock here: only imported projects have one (a folder
        # not yet imported is written by no lock-taking path)
        import db
        with db.read_connection() as conn:
            return sorted(row["id"] for row in conn.execute("select id from projects").fetchall())
    projects = root / "projects"
    if not projects.is_dir():
        return []
    return sorted(p.name for p in projects.iterdir() if p.is_dir() and store.is_safe_id(p.name))


def _locks(stack: ExitStack, project_ids: list[str]) -> None:
    """Every project write lock (sorted), then main._ANN_LOCK, then store._LOCK: the documented
    order (project_lock.py), so no writer can hold one we wait on while waiting on ours."""
    import store
    from project_lock import project_write_lock

    for project_id in project_ids:
        stack.enter_context(project_write_lock(project_id))
    main = sys.modules.get("main")
    if main is not None and hasattr(main, "_ANN_LOCK"):
        stack.enter_context(main._ANN_LOCK)
    stack.enter_context(store._LOCK)


def _remove_abandoned(staging_parent: Path, max_age_s: float = 24 * 3600) -> None:
    """Staging left by a process that died mid-export. Only old ones: another process on this
    workspace (the ops script, a second worker) may be streaming one right now."""
    import time
    for child in staging_parent.iterdir():
        try:
            if time.time() - child.stat().st_mtime > max_age_s:
                shutil.rmtree(child, ignore_errors=True)
        except OSError:
            pass


def take_snapshot(root: Path | None = None, *, live: bool = True, source: dict | None = None) -> Snapshot:
    """Stage a consistent export of ``root`` (default: this server's workspace).

    ``live`` takes the app's locks and, in a database mode, projects Postgres (and R2 in replica
    mode) back to files first. ``live=False`` exports a directory as it is (a restored backup or a
    stopped tenant's volume). Raises ExportBusy while another export of this process runs."""
    if root is None:
        import config
        root = config.WORKSPACE_DIR
    root = Path(root).resolve()
    if not root.is_dir():
        raise ExportError("workspace directory does not exist")
    if not _BUSY.acquire(blocking=False):
        raise ExportBusy("A workspace export is already running. Try again when it finishes.")
    staging_parent = root / STAGING_DIR
    staging = staging_parent / uuid.uuid4().hex
    snapshot = Snapshot(root=root, staging=staging, _release=_BUSY.release)
    try:
        staging_parent.mkdir(mode=0o700, exist_ok=True)
        _remove_abandoned(staging_parent)
        staging.mkdir(mode=0o700)
        mode, replica = _storage_mode() if live else ("files", False)
        snapshot.info.update({"storage_mode": mode, "multi_replica": replica,
                              "source": source or {"kind": "live" if live else "directory"}})
        with ExitStack() as stack:
            if live:
                database = mode != "files"
                project_ids = _project_ids(root, database)
                _locks(stack, project_ids)
                if database:
                    from collab.team_gate import team
                    export_project = team("store").export_project
                    for project_id in project_ids:
                        export_project(project_id)   # the existing projection: Postgres → project files
            _snapshot_tree(snapshot)
            if live and mode != "files":
                _snapshot_database(snapshot, replica)
        _apply_redactions(snapshot)
        snapshot.excluded.sort(key=lambda item: item["path"])
        return snapshot
    except BaseException:
        snapshot.close()
        raise


# ── zip stream ────────────────────────────────────────────────────────────────────────

class _Sink:
    """A write-only, non-seekable file for zipfile (which then writes data descriptors)."""

    def __init__(self):
        self.buffer = bytearray()
        self.position = 0

    def write(self, data) -> int:
        self.buffer += data
        self.position += len(data)
        return len(data)

    def tell(self) -> int:
        return self.position

    def seek(self, *args):
        raise OSError("not seekable")

    def flush(self) -> None:
        pass

    def take(self) -> bytes:
        data = bytes(self.buffer)
        self.buffer.clear()
        return data


def _zip_time(mtime: float) -> tuple:
    stamp = _dt.datetime.fromtimestamp(mtime or 315532800, _dt.timezone.utc)
    if stamp.year < 1980:
        stamp = _dt.datetime(1980, 1, 1, tzinfo=_dt.timezone.utc)
    return stamp.timetuple()[:6]


def _readme(manifest: dict) -> bytes:
    return (
        "OpenTakeoff workspace export\n"
        "============================\n\n"
        f"Created {manifest['created']} from app commit {manifest['app_commit'] or 'unknown'}.\n"
        f"{manifest['project_count']} project(s), {manifest['file_count']} file(s), {manifest['byte_count']} bytes.\n\n"
        "workspace/      every file of the company's workspace: projects (plans, takeoffs, estimates,\n"
        "                versions, bids, change orders, chats), company libraries, settings, contacts, inbox.\n"
        "manifest.json   the size and sha256 of every file, and what was left out and why.\n\n"
        "Credentials, session data, billing records and caches are never exported. Seat passwords are\n"
        "removed: set a new one for each seat after opening the export.\n\n"
        "Open it as a fresh local workspace:\n"
        "    python scripts/workspace_import.py <this zip> <empty folder>\n"
    ).encode()


class ExportStream:
    """The zip as an iterator of byte pieces. The snapshot is closed (staging removed, the export
    lock released) when the zip ends, on error, on ``close()``, or when the stream is dropped, even
    one never started: a client that disconnects before the first piece must not leave the lock held."""

    def __init__(self, snapshot: Snapshot, *, created: str | None = None):
        self.snapshot = snapshot
        self._pieces = _pieces(snapshot, created)

    def __iter__(self):
        return self

    def __next__(self) -> bytes:
        return next(self._pieces)

    def close(self) -> None:
        try:
            self._pieces.close()
        finally:
            self.snapshot.close()

    def __del__(self):
        try:
            self.close()
        except Exception:
            pass


def stream(snapshot: Snapshot, *, created: str | None = None) -> ExportStream:
    return ExportStream(snapshot, created=created)


def _pieces(snapshot: Snapshot, created: str | None) -> Iterator[bytes]:
    try:
        sink = _Sink()
        files = []
        with zipfile.ZipFile(sink, "w", compression=zipfile.ZIP_DEFLATED, compresslevel=6, allowZip64=True) as archive:
            for relative in sorted(snapshot.entries):
                entry = snapshot.entries[relative]
                info = zipfile.ZipInfo(ROOT + relative, date_time=_zip_time(entry.mtime))
                info.compress_type = zipfile.ZIP_STORED if PurePosixPath(relative).suffix.lower() in _STORED else zipfile.ZIP_DEFLATED
                info.external_attr = (stat.S_IFREG | 0o600) << 16
                size = len(entry.data) if entry.data is not None else entry.size
                info.file_size = size
                digest = hashlib.sha256()
                written = 0
                with archive.open(info, "w", force_zip64=size > 0x7FFF0000) as out:
                    if entry.data is not None:
                        digest.update(entry.data)
                        out.write(entry.data)
                        written = len(entry.data)
                    else:
                        with entry.source.open("rb") as handle:
                            while written < size:
                                chunk = handle.read(min(CHUNK, size - written))
                                if not chunk:
                                    break   # truncated after the snapshot: export what is there, recorded as such
                                digest.update(chunk)
                                out.write(chunk)
                                written += len(chunk)
                                if len(sink.buffer) >= CHUNK:
                                    yield sink.take()
                files.append({"path": relative, "bytes": written, "sha256": digest.hexdigest()})
                if sink.buffer:
                    yield sink.take()
            manifest = {
                "schema": SCHEMA,
                "app_commit": app_commit(),
                "created": created or _dt.datetime.now(_dt.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
                "root": ROOT,
                "project_count": snapshot.project_count,
                "file_count": len(files),
                "byte_count": sum(item["bytes"] for item in files),
                **snapshot.info,
                "files": files,
                "excluded": snapshot.excluded,
                "redacted": snapshot.redacted,
            }
            archive.writestr(_info(README), _readme(manifest))
            archive.writestr(_info(MANIFEST), json.dumps(manifest, indent=1, ensure_ascii=False).encode())
        yield sink.take()
    finally:
        snapshot.close()


def _info(name: str) -> zipfile.ZipInfo:
    info = zipfile.ZipInfo(name, date_time=_zip_time(_dt.datetime.now(_dt.timezone.utc).timestamp()))
    info.compress_type = zipfile.ZIP_DEFLATED
    info.external_attr = (stat.S_IFREG | 0o600) << 16
    return info


def export_to_file(destination: Path, root: Path | None = None, *, live: bool = True, source: dict | None = None) -> dict:
    """Write the export zip to ``destination`` (atomically); returns the manifest."""
    destination = Path(destination)
    snapshot = take_snapshot(root, live=live, source=source)
    temporary = destination.with_name(destination.name + "." + uuid.uuid4().hex + ".tmp")
    try:
        flags = os.O_WRONLY | os.O_CREAT | os.O_EXCL | getattr(os, "O_BINARY", 0)
        fd = os.open(temporary, flags, 0o600)
        with os.fdopen(fd, "wb") as out:
            for piece in stream(snapshot):
                out.write(piece)
            out.flush()
            os.fsync(out.fileno())
        try:
            os.chmod(temporary, 0o600)
        except OSError:
            pass
        os.replace(temporary, destination)
    finally:
        snapshot.close()
        temporary.unlink(missing_ok=True)
    with zipfile.ZipFile(destination) as archive:
        return json.loads(archive.read(MANIFEST))


def filename(created: _dt.datetime | None = None) -> str:
    created = created or _dt.datetime.now(_dt.timezone.utc)
    return f"opentakeoff-workspace-{created.strftime('%Y%m%d-%H%M%S')}.zip"


# ── import ────────────────────────────────────────────────────────────────────────────

class WorkspaceImportError(RuntimeError):
    """The zip is not a valid workspace export, or it does not match its manifest."""


_LEGACY_EXCLUDED_FILES = {name for name in EXCLUDED_FILES if name != "folder_backup.json"}


def _legacy_exporter_excluded(name: str) -> bool:
    """Whether exporters predating the hardened rules would already have excluded ``name``."""
    path = PurePosixPath(name)
    if any(part in EXCLUDED_DIRS for part in path.parts[:-1]):
        return True
    if name in _LEGACY_EXCLUDED_FILES:
        return True
    for suffix in ("-wal", "-shm", "-journal"):
        if name.endswith(suffix) and name[: -len(suffix)] in _LEGACY_EXCLUDED_FILES:
            return True
    return any(fnmatch.fnmatchcase(path.name, pattern) for pattern, _ in EXCLUDED_PATTERNS)


def _is_git_or_seat_control(name: str) -> bool:
    parts = _normalized_parts(name)
    if parts and parts[0] == "otp_users.json" and name != "otp_users.json":
        return True
    return any(part == ".git" or re.fullmatch(r"(?:git|gitatt|gitmod)~[0-9]+", part) for part in parts)


def _discard_legacy_member(name: str) -> bool:
    # Genuine older exports could contain paths that only the hardened rules exclude
    # (e.g. folder_backup.json, .gitattributes/.gitmodules, mixed-case or colon-named
    # paths such as Bids/Secrets/quote.pdf or notes/secrets: draft.pdf, or a file named
    # .cache). Verify their bytes against the manifest, skip writing them, and list them.
    if not excluded_reason(name):
        return False
    if _unsafe_member_path(name) or _is_git_or_seat_control(name) or _legacy_exporter_excluded(name):
        return False
    return True


def _expected_byte_count(item: dict, relative: str) -> int:
    expected_bytes = item.get("bytes")
    if isinstance(expected_bytes, bool) or not isinstance(expected_bytes, int) or expected_bytes < 0:
        raise WorkspaceImportError(f"invalid byte count in manifest: {relative!r}")
    return expected_bytes


def _safe_member(name: str) -> str:
    path = PurePosixPath(name)
    if _unsafe_member_path(name):
        raise WorkspaceImportError(f"unsafe path in export: {name!r}")
    if excluded_reason(name) and not _discard_legacy_member(name):
        raise WorkspaceImportError(f"excluded workspace path in export: {name!r}")
    return path.as_posix()


def import_export(zip_path: Path, destination: Path) -> dict:
    """Open an export as a fresh files-mode workspace at ``destination`` (which must be missing or
    empty). Every file's size and sha256 is checked against the manifest while it is written; any
    mismatch, missing or unlisted file removes what was written and raises. Returns a summary."""
    zip_path, destination = Path(zip_path), Path(destination)
    if destination.exists() and any(destination.iterdir()):
        raise WorkspaceImportError("destination is not empty")
    with zipfile.ZipFile(zip_path) as archive:
        try:
            manifest = json.loads(archive.read(MANIFEST))
        except KeyError:
            raise WorkspaceImportError("not a workspace export: manifest.json is missing") from None
        if manifest.get("schema") != SCHEMA:
            raise WorkspaceImportError(f"unsupported export schema {manifest.get('schema')!r}")
        expected = {}
        for item in manifest["files"]:
            relative = _safe_member(item["path"])
            _expected_byte_count(item, relative)
            expected[relative] = item
        members = {}
        for info in archive.infolist():
            if info.is_dir() or info.filename in (MANIFEST, README):
                continue
            if not info.filename.startswith(ROOT):
                raise WorkspaceImportError(f"unexpected entry outside workspace/: {info.filename!r}")
            relative = _safe_member(info.filename[len(ROOT):])
            if stat.S_ISLNK(info.external_attr >> 16):
                raise WorkspaceImportError(f"symbolic link in export: {relative!r}")
            if relative not in expected:
                raise WorkspaceImportError(f"file not listed in the manifest: {relative!r}")
            members[relative] = info
        missing = sorted(set(expected) - set(members))
        if missing:
            raise WorkspaceImportError(f"{len(missing)} file(s) listed in the manifest are missing, e.g. {missing[0]!r}")
        if len(members) != manifest.get("file_count") or sum(i["bytes"] for i in expected.values()) != manifest.get("byte_count"):
            raise WorkspaceImportError("manifest counts do not match its file list")
        discarded = []
        created_destination = not destination.exists()
        destination.mkdir(parents=True, exist_ok=True)
        try:
            for relative in sorted(members):
                item = expected[relative]
                target = destination / relative
                discard = _discard_legacy_member(relative)
                if not discard:
                    target.parent.mkdir(parents=True, exist_ok=True)
                expected_bytes = _expected_byte_count(item, relative)
                digest = hashlib.sha256()
                size = 0
                with archive.open(members[relative]) as src, (nullcontext(None) if discard else target.open("xb")) as dst:
                    while True:
                        chunk = src.read(min(CHUNK, expected_bytes - size + 1))
                        if not chunk:
                            break
                        size += len(chunk)
                        if size > expected_bytes:
                            raise WorkspaceImportError(f"checksum mismatch: {relative!r}")
                        digest.update(chunk)
                        if dst is not None:
                            dst.write(chunk)
                if size != expected_bytes or digest.hexdigest() != item["sha256"]:
                    raise WorkspaceImportError(f"checksum mismatch: {relative!r}")
                if discard:
                    discarded.append(relative)
                else:
                    target.chmod(0o600)
            _restore_redacted(destination)
        except BaseException:
            if created_destination:
                shutil.rmtree(destination, ignore_errors=True)
            else:
                for child in destination.iterdir():
                    shutil.rmtree(child) if child.is_dir() and not child.is_symlink() else child.unlink()
            raise
    marker = {"schema": SCHEMA, "imported_utc": _dt.datetime.now(_dt.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
              "export_created": manifest.get("created"), "export_app_commit": manifest.get("app_commit"),
              "files": manifest["file_count"], "bytes": manifest["byte_count"], "projects": manifest.get("project_count")}
    if discarded:
        marker["discarded_host_settings"] = discarded
    (destination / ".workspace_import.json").write_text(json.dumps(marker, indent=2))
    return {**marker, "redacted": manifest.get("redacted", []), "destination": str(destination)}


def _restore_redacted(destination: Path) -> None:
    """Seats arrive without password hashes. Give each an unusable one, so sign-in refuses it
    cleanly until an operator sets a new password (scripts/otp_user.py)."""
    seats = destination / "otp_users.json"
    if not seats.is_file():
        return
    import secrets

    def unusable() -> str:
        # otp_users.hash_password's format, over random bytes no password derives to
        return "scrypt$" + base64.b64encode(secrets.token_bytes(16)).decode() + "$" + base64.b64encode(secrets.token_bytes(32)).decode()

    rows = json.loads(seats.read_text())
    for row in rows if isinstance(rows, list) else []:
        if isinstance(row, dict):
            row["pw"] = unusable()
    seats.write_text(json.dumps(rows, indent=2, ensure_ascii=False))


def verify_zip(zip_path: Path) -> dict:
    """Check every file of an export against its manifest without extracting it."""
    with zipfile.ZipFile(zip_path) as archive:
        manifest = json.loads(archive.read(MANIFEST))
        if manifest.get("schema") != SCHEMA:
            raise WorkspaceImportError(f"unsupported export schema {manifest.get('schema')!r}")
        for item in manifest["files"]:
            relative = _safe_member(item["path"])
            expected_bytes = _expected_byte_count(item, relative)
            digest = hashlib.sha256()
            size = 0
            with archive.open(ROOT + relative) as src:
                while True:
                    chunk = src.read(min(CHUNK, expected_bytes - size + 1))
                    if not chunk:
                        break
                    size += len(chunk)
                    if size > expected_bytes:
                        raise WorkspaceImportError(f"checksum mismatch: {item['path']!r}")
                    digest.update(chunk)
            if size != expected_bytes or digest.hexdigest() != item["sha256"]:
                raise WorkspaceImportError(f"checksum mismatch: {item['path']!r}")
    return manifest
