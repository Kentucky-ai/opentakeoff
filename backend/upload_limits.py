"""Upload writes and archive checks; the trial quotas of the hosted service do not apply to this app."""
from __future__ import annotations
from platform_compat import fcntl
from contextlib import contextmanager
from contextvars import ContextVar
from pathlib import Path
from fastapi import HTTPException
import config
import store

PROJECT_BYTES = 100 * 1024 * 1024
TOTAL_BYTES = 1024 * 1024 * 1024
_CREDIT = ContextVar('otp_upload_credit', default=None)


def trial():
    """No trial quotas in this app."""
    return False


def refusal(message):
    return HTTPException(402, detail={'code': 'trial_upload_limit', 'message': message, 'upgrade_url': '/billing'})


@contextmanager
def locked():
    root = Path(config.WORKSPACE_DIR)
    root.mkdir(parents=True, exist_ok=True)
    with (root / '.upload_quota.lock').open('a') as lock:
        fcntl.flock(lock, fcntl.LOCK_EX)
        yield


@contextmanager
def assembled_from(directory):
    """Final retained data replaces these temporary chunks rather than adding to them."""
    token = _CREDIT.set(Path(directory))
    try:
        yield
    finally:
        _CREDIT.reset(token)


def _size(root):
    credit = _CREDIT.get()
    total = 0
    for path in root.rglob('*') if root.exists() else []:
        # .export-staging holds hard links of files already counted (a workspace export in progress)
        if path.is_file() and path.name != '_assembled' and not (credit and path.is_relative_to(credit)) and '.export-staging' not in path.parts:
            total += path.stat().st_size
    return total


def _check(path, amount):
    path = Path(path)
    relative = path.relative_to(store.PROJECTS_DIR)
    project = store.PROJECTS_DIR / relative.parts[0]
    old = path.stat().st_size if path.is_file() else 0
    delta = amount - old
    if _size(project) + delta > PROJECT_BYTES:
        raise refusal('Trial projects can store up to 100 MB. Remove an upload or upgrade to continue.')
    if _size(Path(config.WORKSPACE_DIR)) + delta > TOTAL_BYTES:
        raise refusal('Your trial workspace has reached its 1 GB storage allowance. Remove an upload or upgrade to continue.')


def check_expansion(path, amount):
    if trial():
        with locked():
            _check(path, amount)


def write(path, data):
    # Every tenant's bytes go through the workspace writer (an atomic local file, or the
    # multi-replica object store): a trial's local-only write was invisible to other replicas.
    from collab import workspace
    path = Path(path)
    if not trial():
        workspace.write_bytes(path, data)
        return
    with locked():
        _check(path, len(data))
        workspace.write_bytes(path, data)


def write_file(path, source):
    """write() for a file that is already on disk: copied in pieces (never held whole in memory) into a temp file beside
    the target, flushed, then renamed over it. A multi-replica workspace publishes the bytes through write()."""
    import os
    import shutil
    import uuid
    from collab import workspace
    path, source = Path(path), Path(source)
    if workspace.enabled():
        return write(path, source.read_bytes())
    if trial():
        with locked():
            _check(path, source.stat().st_size)
    path.parent.mkdir(parents=True, exist_ok=True)
    temp = path.with_name(path.name + '.' + uuid.uuid4().hex + '.tmp')
    try:
        with source.open('rb') as src, open(temp, 'wb') as out:
            shutil.copyfileobj(src, out, 1 << 20)
            out.flush()
            os.fsync(out.fileno())
        temp.replace(path)
    finally:
        temp.unlink(missing_ok=True)
    workspace.fsync_dir(path.parent)
    return path.stat().st_size


async def read(upload):
    if not trial():
        return await upload.read()
    data = await upload.read(PROJECT_BYTES + 1)
    if len(data) > PROJECT_BYTES:
        raise refusal('Trial projects can store up to 100 MB. Upload a smaller file or upgrade to continue.')
    return data


@contextmanager
def new_project():
    if not trial():
        yield
        return
    # No project count: a trial is bounded by its storage and AI credits, not by how many projects it holds
    # (owner 2026-10-19: "there should be no project limit"; the tour sample and archived projects had filled 3 slots).
    yield


def extract_archive(archive, info, path):
    if not trial():
        size = archive.extract(info, path)
    else:
        with locked():
            _check(path, info.file_size)
            size = archive.extract(info, path, before_write=lambda amount: _check(path, amount))
    from collab import workspace
    if workspace.enabled():
        # an imported plan is streamed to local disk; publish it like any upload so every replica has it
        workspace.write_bytes(path, Path(path).read_bytes())
    return size
