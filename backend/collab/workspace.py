"""Workspace documents and files: local files for the single-user app, the shared store for a Team workspace.

Files mode (the desktop app) reads and writes the workspace folder: atomic, flushed replaces and per-process locks.
Replica mode (OTP_MULTI_REPLICA=1, a Team workspace served by several servers) keeps the same documents in Postgres and
the files in R2; that half is collab.team.replica, in the private repository only, and every function here hands over
to it only when replica mode is on.
"""
from contextlib import contextmanager
from functools import wraps
import json
import os
from pathlib import Path
import re
import threading
import uuid

import durable


def enabled():
    return os.getenv('OTP_MULTI_REPLICA', '0') == '1'


def _replica():
    from collab.team_gate import team
    return team("replica")


def synchronized(name):
    lock = Lock(name)
    def decorate(fn):
        @wraps(fn)
        def run(*args, **kwargs):
            with lock:
                return fn(*args, **kwargs)
        return run
    return decorate


def storage_config():
    return _replica().storage_config()


def validate():
    if not enabled():
        return
    _replica().validate()


def workspace_root():
    import config
    return Path(config.WORKSPACE_DIR)


def key(path):
    root = workspace_root().resolve()
    return Path(path).resolve().relative_to(root).as_posix()


class Lock:
    """A reentrant lock; in replica mode also a transaction lock across processes (collab.team.replica.locked)."""
    def __init__(self, name):
        self.name = name
        self.local = threading.RLock()
        self.state = threading.local()

    def __enter__(self):
        self.local.acquire()
        manager = _replica().locked(self.name) if enabled() else None
        entered = False
        try:
            if manager:
                manager.__enter__()
                entered = True
            if not hasattr(self.state, 'stack'):
                self.state.stack = []
            self.state.stack.append(manager)
        except BaseException:
            if entered:
                import sys
                manager.__exit__(*sys.exc_info())
            self.local.release()
            raise
        return self

    def __exit__(self, *error):
        try:
            manager = self.state.stack.pop()
            return manager.__exit__(*error) if manager else None
        finally:
            self.local.release()


def read_json(path, default=None):
    if enabled():
        return _replica().read_json(path, default)
    try:
        return json.loads(Path(path).read_text())
    except (OSError, ValueError):
        return default


def write_json(path, data):
    if enabled():
        return _replica().write_json(path, data)
    atomic_write(path, json.dumps(data, ensure_ascii=False).encode(), mode=0o600)


def atomic_write(path, data, *, mode=None, parents=True, before_replace=None):
    """Replace a local file so a reader, or a crash, sees the old bytes or all of the new ones:
    a temp file beside it, flushed to disk, renamed over it, and the rename itself flushed.
    Without the flushes a power loss after the rename can leave an empty or partial file.
    `parents=False` raises FileNotFoundError instead of re-creating a deleted folder.
    `before_replace(path)` runs once the new bytes are safely on disk and just before they replace the old ones, so a write
    that fails earlier changes nothing at all (store.keep_previous_save uses it)."""
    path = Path(path)
    if parents:
        path.parent.mkdir(parents=True, exist_ok=True)
    temp = path.with_name(path.name + '.' + uuid.uuid4().hex + '.tmp')
    try:
        with open(temp, 'wb') as out:
            out.write(data)
            out.flush()
            os.fsync(out.fileno())
        if mode is not None:
            temp.chmod(mode)
        if before_replace is not None:
            before_replace(path)
        durable.os_replace(temp, path)   # retried on Windows while antivirus or an indexer briefly holds the file
    finally:
        temp.unlink(missing_ok=True)   # only still there when the write failed
    fsync_dir(path.parent)
    return len(data)


def fsync_dir(directory):
    """Make a rename inside `directory` durable."""
    if not hasattr(os, "O_DIRECTORY"):   # Windows: no directory handles to fsync; the rename is still atomic
        return
    try:
        handle = os.open(directory, os.O_RDONLY | os.O_DIRECTORY)
    except OSError:   # a platform without directory handles: the rename is still atomic
        return
    try:
        os.fsync(handle)
    finally:
        os.close(handle)


def document_paths(directory):
    return _replica().document_paths(directory)


def delete_document(path):
    if enabled():
        _replica().delete_document(path)
    else:
        Path(path).unlink(missing_ok=True)


def write_bytes(path, data, *, replace=False):
    path = Path(path)
    if not enabled():
        return atomic_write(path, data)
    return _replica().write_bytes(path, data, replace=replace)


def materialize(path):
    path = Path(path)
    if not enabled():
        return path
    return _replica().materialize(path)


def _materialize_row(row):
    return _replica()._materialize_row(row)


def hydrate(directory):
    """Refresh named input paths for parsers that enumerate a source directory (replica mode only)."""
    if not enabled():
        return
    _replica().hydrate(directory)


def delete_tree(directory):
    _replica().delete_tree(directory)


def append_events(path, rows, max_bytes=None):
    """Append whole batches with an optional per-stream byte cap (replica mode)."""
    return _replica().append_events(path, rows, max_bytes)


def events(path):
    return _replica().events(path)


@contextmanager
def event_writer(path):
    if not enabled():
        with Path(path).open('a') as stream:
            yield stream
        return
    import io
    stream = io.StringIO()
    yield stream
    append_events(path, [json.loads(line) for line in stream.getvalue().splitlines() if line.strip()])


async def upload_middleware(request, call_next):
    """Serialize source manifests without holding a thread lock across awaits (replica mode)."""
    match = re.fullmatch(r'/api/projects/([a-zA-Z0-9_-]+)/(upload|attachments|upload-chunk|takeoff-plans|ingest-audio)', request.url.path)
    if not enabled() or request.method != 'POST' or not match:
        return await call_next(request)
    return await _replica().upload_lock(request, call_next, match[1])
