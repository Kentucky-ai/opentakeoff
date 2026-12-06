"""Workspace sync (every signed-in account) and Cloud Backup (the paid add-on that keeps a history of nightly copies).

Sync (on by default for every signed-in app that has accepted the Kentucky AI Terms, free accounts included; Settings →
AI & data turns it off): the scheduler
backs the workspace up nightly AND after changes (once the workspace has been quiet for a look, at most every
CHANGE_GAP_S). Before the first automatic upload the app shows a one-time notice ("Your workspace syncs to your account ...",
SyncNotice.jsx); nothing is uploaded on a schedule until it has been shown. A run whose content
is the same as the last backup's (the manifest's per-file sha256) is not uploaded again. An upload that cannot reach
Kentucky AI stays queued (the spooled zip) and is sent as soon as the account is back online.

Where it goes: an account with the Cloud Backup add-on uploads to /v1/backups (history and retention, below), never to
both. Any other signed-in account uploads to /app/workspace-sync, the same upload protocol, where the platform keeps the
person's LATEST copy, which they can download or restore here ("Restore from a backup" → the latest sync).

Model training: unless the person turns it off (Settings → AI & data, "Help improve Kentucky AI models"; on by default and
said plainly at sign-in and in the one-time notice), synced workspaces are also used to train and improve Kentucky AI
models. The preference lives on the account: GET/POST /api/ka/app/data-preferences {training: bool} (a change is sent at
once, queued if it cannot go, 404 tolerated until the platform serves it; a change made elsewhere is read back). Every
upload also carries ``training_opt_in``. Sync keeps working with training off.

  POST /app/workspace-sync/ {filename,size,sha256,training_opt_in,deleted_projects}   201 Sync; 200 the same unfinished upload (resume) or
                                         the complete latest when the sha256 is the same (nothing to send)
  PUT  /app/workspace-sync/{id}/content  as /v1/backups below
  GET  /app/workspace-sync/latest        Sync {id, filename, size, sha256, completed_at} or 404 not_found
  GET  /app/workspace-sync/latest/download   the zip (X-Sha256), Range supported
  GET/POST /app/data-preferences        {training: bool}
  Refusals: 403 terms_required, 413 too_large (over the free copy's max_bytes), 429 too_soon {retry_after_s}; no 402

What it is: the "Download everything" zip (workspace_export.py), uploaded to the platform and kept there, with
"Back up now" in Settings → AI & data and a restore that reads from it (workspace_restore.py). It is a paid feature like
the others (kentucky_ai.py: ``FEATURES["cloud_backup"]``, every call through ``kentucky_ai.call``/``stream``):

- Without the extension, or signed out, NOTHING leaves this computer and nothing here calls the platform: the scheduler asks
  only the local sign-in state first, and every upload path raises :class:`kentucky_ai.PaidFeatureLocked`.
- It never blocks the app. A run is one background thread (one at a time); the zip is spooled to ``cloud_backup/`` in the
  workspace (workspace_export holds its locks only to take the snapshot, then writers go on), then uploaded in parts.
- Resumable and checked: each part carries its sha256, the server's list of received parts is the truth, and the whole
  file's sha256 is checked by the platform at ``complete`` and again here. A run killed half way (the app closed, the
  network gone) is picked up by the next tick from the spooled file: only the missing parts are sent.
- Nightly: due once per night after 02:00 local time; an app that was closed at 02:00 runs it the next time it is open. A
  failure is shown (code + words) and retried later with a growing wait (15 min doubling to 6 h); a refused payment waits until
  tomorrow night, and Back up now always tries at once.

The wire contract (the platform's, fixed; tests/fake_ka_platform.py serves exactly it), under /api/ka, the app's OAuth token,
errors ``{error:{code,message}}``, sizes in bytes, times ISO UTC:

  GET  /extensions/cloud-backup/        {available, added, state: active|read_only|deleted, price_month_usd, included_bytes,
                                         used_bytes, deletes_at}   (read_only = cancelled, 30 days of list + download only)
  POST /v1/backups {filename,size,sha256}   -> 201 {id, state:"uploading", received, chunk_size, upload_url, ...}; the same
                                         triple with an unfinished upload returns that one with 200 (resume)
  PUT  /v1/backups/{id}/content         raw bytes + Content-Range: bytes start-end/size, in order (start == received), up to 64 MiB
                                         -> 200 {id, state, received}; on the last byte the server checks the sha256 -> "complete"
                                         or 422 sha256_mismatch (discarded); a wrong start -> 409 wrong_offset {received}
  GET  /v1/backups                      {data: [{id, filename, size, sha256, state, kind: nightly|monthly, created_at,
                                         completed_at}] newest first, storage: {state, used_bytes, included_bytes, deletes_at}}
  GET  /v1/backups/{id}                 one backup
  GET  /v1/backups/{id}/download        the zip (X-Sha256), Range supported
  Errors: 400 bad_request, 401, 403 not_admin | not_added | read_only, 404 not_found, 409 wrong_offset, 413 too_large,
  422 sha256_mismatch, 402 payment_required | spend_limit. There is no quota refusal: over the included 50 GB is billed
  ($1 per started 25 GB), so the screen shows usage and the overage; 413 too_large is one file over 50 GiB. Any member's app may upload; only owners/admins list, download and
  restore (the rest are told backups are managed by their company admins). Retention is the platform's (30 daily + 12 monthly).
"""
from __future__ import annotations
import durable

import hashlib
import json
import logging
import os
import re
import threading
import time
from datetime import datetime, timedelta
from pathlib import Path

import config
import kentucky_ai
import kentucky_link

log = logging.getLogger("spline.cloud_backup")

FEATURE = "cloud_backup"
ROUTE = "/v1/backups"
SYNC_FEATURE = "workspace_sync"       # free for every signed-in account with accepted Terms (kentucky_ai.FREE_SERVICES)
SYNC_ROUTE = "/app/workspace-sync"
LATEST = "latest"                     # the backup id that names the account's latest synced copy (restore, download)
CHUNK_BYTES = 8 * 1024 * 1024         # the platform names the chunk size it wants at upload start; this is only the fallback
PASS = (400, 402, 403, 404, 409, 413, 422, 429)   # statuses the platform answers with its own error code: read here, not "locked"
GB = 10 ** 9                          # decimal, as the platform states its quotas ("50 GB included" is 50 * 10^9 bytes)
NIGHTLY_HOUR = 2                      # local time: the nightly backup is due once it is past 02:00
TICK_S = 600                          # the scheduler looks every ten minutes
RETRY_FIRST_S = 15 * 60
RETRY_MAX_S = 6 * 3600
OFFLINE_RETRY_MAX_S = 30 * 60         # an upload that could not reach Kentucky AI is tried again at least this often
CHANGE_GAP_S = 3600                   # a sync after changes waits at least this long after the last one
CHUNK_ATTEMPTS = 3
_ID = re.compile(r"^[A-Za-z0-9_-]{1,64}$")
_RUN_LOCK = threading.Lock()
_STATE_LOCK = threading.Lock()
_sleep = time.sleep                   # tests replace it: no real waiting between part retries
_remote_cache: dict = {"at": 0.0, "value": None}
_ext_cache: dict = {"at": 0.0, "value": None}


def forget_platform_answers() -> None:
    """Drop what the platform said about the add-on and its backups: the app has just learned something changed (a Marketplace
    change, window focus) and the next look asks afresh. A removed Cloud Backup's "Back up now" then refuses at once instead of
    being accepted on a minute-old "active" and failing as read-only (app e2e 2026-11-25)."""
    _ext_cache.update(at=0.0, value=None)
    _remote_cache.update(at=0.0, value=None)


kentucky_link.on_refresh(forget_platform_answers)


class CloudBackupError(Exception):
    """A backup that could not be made or read; ``code`` is for the screen, the message is in the person's words."""

    def __init__(self, code: str, message: str, *, retry: bool = True, retry_after: float | None = None):
        super().__init__(message)
        self.code, self.message, self.retry, self.retry_after = code, message, retry, retry_after


def root() -> Path:
    return Path(config.WORKSPACE_DIR) / "cloud_backup"


def _state_path() -> Path:
    return root() / "state.json"


def _spool_path() -> Path:
    return root() / "current.zip"


def hosted() -> bool:
    """A hosted (Postgres) workspace is backed up by its operator, not from here."""
    from collab.config import enabled
    return bool(enabled())


def fmt_bytes(n) -> str:
    n = float(n or 0)
    for unit in ("bytes", "KB", "MB", "GB", "TB"):
        if n < 1000 or unit == "TB":
            return f"{int(n)} bytes" if unit == "bytes" else f"{n:.1f} {unit}"
        n /= 1000
    return ""


# ── state: one small file, written atomically ────────────────────────────────

def _load() -> dict:
    try:
        d = json.loads(_state_path().read_text())
        return d if isinstance(d, dict) else {}
    except (OSError, ValueError):
        return {}


def _save(state: dict) -> None:
    with _STATE_LOCK:
        root().mkdir(parents=True, exist_ok=True)
        tmp = _state_path().with_suffix(".tmp")
        tmp.write_text(json.dumps(state, indent=2))
        durable.replace(tmp, _state_path())


def _update(**fields) -> dict:
    state = _load()
    state.update(fields)
    _save(state)
    return state


def _sha256_file(path: Path) -> str:
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for chunk in iter(lambda: f.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


# ── sync settings and what changed ───────────────────────────────────────────

def sync_enabled(state: dict | None = None) -> bool:
    """Sync is on unless the person turned it off (Settings → AI & data)."""
    return (state if state is not None else _load()).get("sync_enabled", True) is not False


def set_sync(enabled: bool) -> dict:
    return _update(sync_enabled=bool(enabled))


def mark_notice_shown() -> dict:
    return _update(notice_shown=time.time())


def training_enabled(state: dict | None = None) -> bool:
    """"Help improve Kentucky AI models": on unless the person turned it off. Independent of sync."""
    return (state if state is not None else _load()).get("training_opt_in", True) is not False


def set_training(enabled: bool) -> dict:
    _update(training_opt_in=bool(enabled), training_pending=True)
    send_training_preference()
    return _load()


PREFS_ROUTE = "/app/data-preferences/"
PREFS_READ_S = 3600                   # a change made on the website is read back at most this often


def send_training_preference() -> bool:
    """Keep the training preference and the account's in step. A change made here is POSTed now (it governs the latest
    snapshot too) and stays queued when it cannot go: signed out, offline, or a platform without the route yet (404). With
    nothing to send, the account's own value is read back (changed on the website), at most every PREFS_READ_S. True when
    nothing is left to send. Never raises."""
    state = _load()
    if not sync_allowed():
        return not state.get("training_pending")
    try:
        if state.get("training_pending"):
            r = kentucky_ai.call(SYNC_FEATURE, "POST", PREFS_ROUTE, json_body={"training": training_enabled(state)},
                                 timeout=20, gate=False, passthrough=PASS)
            if 200 <= r.status_code < 300:
                _update(training_pending=False, training_sent_at=time.time(), training_read_at=time.time())
                return True
            return False
        if time.time() - float(state.get("training_read_at") or 0) < PREFS_READ_S:
            return True
        r = kentucky_ai.call(SYNC_FEATURE, "GET", PREFS_ROUTE, timeout=20, gate=False, passthrough=PASS)
        fields = {"training_read_at": time.time()}
        if r.status_code == 200 and isinstance(_json(r).get("training"), bool):
            fields["training_opt_in"] = _json(r)["training"]
        _update(**fields)
        return True
    except (kentucky_ai.PaidServiceError, kentucky_ai.PaidFeatureLocked):
        return not state.get("training_pending")


def sync_allowed() -> bool:
    """Sync is part of every signed-in account that has accepted the current Terms (ka_terms.py), free or paid."""
    if hosted() or not kentucky_ai.signed_in_now():
        return False
    import ka_terms
    return not ka_terms.needs_acceptance()


def _target() -> tuple[str, str]:
    """(feature, route) an upload goes to: Cloud Backup's history when the company has it, else the account's sync copy."""
    return (FEATURE, ROUTE) if mode() == "active" else (SYNC_FEATURE, SYNC_ROUTE)


def _require_sync() -> None:
    if not kentucky_ai.signed_in_now():
        raise kentucky_ai.PaidFeatureLocked(SYNC_FEATURE, "Sign in to Kentucky AI to sync this workspace.", signed_in=False)
    if not sync_allowed():
        raise CloudBackupError("terms_required", "Agree to the Kentucky AI Terms of Service and Privacy Policy to sync this "
                                                 "workspace.", retry=False)


def sync_view() -> dict:
    """GET /api/workspace/cloud-backup/sync: what the one-time notice and the Settings switch need, cheaply."""
    if hosted():
        return {"available": False, "active": False, "enabled": False, "notice": False}
    state = _load()
    active = sync_allowed()
    enabled = sync_enabled(state)
    return {"available": True, "active": active, "enabled": enabled, "notice": active and enabled and not state.get("notice_shown"),
            "training": training_enabled(state)}


def fingerprint(root_dir: Path | None = None) -> str:
    """A cheap summary of the workspace as the backup sees it (every kept file's path, size and modification time; the
    same exclusions as the export). It changes when anything that would be backed up changes."""
    import workspace_export
    base = Path(root_dir or config.WORKSPACE_DIR)
    h = hashlib.sha256()
    for directory, dirnames, filenames in os.walk(base):
        here = Path(directory)
        rel_dir = here.relative_to(base)
        dirnames[:] = sorted(d for d in dirnames if d != workspace_export.STAGING_DIR
                             and not workspace_export.excluded_reason((rel_dir / d).as_posix(), is_dir=True, upload=True))
        for name in sorted(filenames):
            rel = (rel_dir / name).as_posix()
            if workspace_export.excluded_reason(rel, upload=True):
                continue
            try:
                st = (here / name).lstat()
            except OSError:
                continue
            h.update(f"{rel}\0{st.st_size}\0{st.st_mtime_ns}\n".encode())
    return h.hexdigest()


def content_digest(zip_path: Path) -> str:
    """What a backup holds, from its manifest (each file's path and sha256): equal digests are the same content, whatever
    the zip's own timestamps. "" when it cannot be read."""
    import zipfile
    try:
        with zipfile.ZipFile(zip_path) as z:
            manifest = json.loads(z.read("manifest.json"))
    except (OSError, KeyError, ValueError, zipfile.BadZipFile):
        return ""
    files = sorted((str(f.get("path")), str(f.get("sha256"))) for f in manifest.get("files") or [] if isinstance(f, dict))
    return hashlib.sha256(json.dumps(files).encode()).hexdigest()


def project_ids(zip_path: Path) -> list[str]:
    """The projects a backup holds (``workspace/projects/<id>/...`` in its manifest)."""
    import zipfile
    try:
        with zipfile.ZipFile(zip_path) as z:
            manifest = json.loads(z.read("manifest.json"))
    except (OSError, KeyError, ValueError, zipfile.BadZipFile):
        return []
    ids = {str(f.get("path", "")).split("/")[1] for f in manifest.get("files") or []
           if isinstance(f, dict) and str(f.get("path", "")).startswith("projects/") and str(f.get("path", "")).count("/") >= 2}
    return sorted(ids)


def _synced(state: dict) -> dict:
    """The newest of the last upload and the last run that found nothing new: {at, fingerprint, content}."""
    a, b = state.get("last_success") or {}, state.get("last_unchanged") or {}
    return a if float(a.get("at") or 0) >= float(b.get("at") or 0) else b


def next_due(state: dict, now: datetime | None = None) -> datetime:
    """When the next nightly run is due: the first 02:00 local after the last success (or the most recent 02:00 if never)."""
    now = now or datetime.now()
    boundary = now.replace(hour=NIGHTLY_HOUR, minute=0, second=0, microsecond=0)
    if now < boundary:
        boundary -= timedelta(days=1)          # last night's 02:00 is the one that counts until tonight's
    last = _synced(state).get("at")
    if last and datetime.fromtimestamp(last) >= boundary:
        return boundary + timedelta(days=1)
    return boundary


def next_run_at(state: dict, now: datetime | None = None) -> tuple[datetime, bool]:
    """When the scheduler will actually start the next backup, and whether that is within minutes. next_due() can be in the
    past (never backed up: last night's 02:00), and a failed run waits for its retry time; the scheduler then starts it on
    its next look (every TICK_S). The screen showed "next <today 02:00>" for a first backup that ran ten minutes later
    (app e2e 2026-11-25): this never returns a time already past."""
    now = now or datetime.now()
    due = next_due(state, now)
    if state.get("retry_at"):
        due = max(due, datetime.fromtimestamp(state["retry_at"]))
    if due > now:
        return due, due - now <= timedelta(seconds=TICK_S)
    look = (_last_tick or now.timestamp()) + TICK_S           # the scheduler's next look (a fresh app: one tick from now)
    return max(now, datetime.fromtimestamp(look)), True


def is_due(state: dict, now: datetime | None = None) -> bool:
    now = now or datetime.now()
    if state.get("retry_at") and time.time() < state["retry_at"]:
        return False
    return next_due(state, now) <= now


# ── the run ──────────────────────────────────────────────────────────────────

def _spool_zip(state: dict) -> dict:
    """Take the workspace snapshot and write the zip to the spool file; returns its upload record."""
    import workspace_export
    root().mkdir(parents=True, exist_ok=True)
    spool = _spool_path()
    spool.unlink(missing_ok=True)
    try:
        snapshot = workspace_export.take_snapshot(upload=True)
    except workspace_export.ExportBusy:
        raise CloudBackupError("busy", "A workspace download is running. The backup will go as soon as it has finished.") from None
    except workspace_export.ExportError as e:
        raise CloudBackupError("export_failed", f"The workspace could not be copied for backup ({e}). Nothing was changed.") from None
    h, size = hashlib.sha256(), 0
    tmp = spool.with_suffix(".part")
    with open(tmp, "wb") as out:
        for chunk in workspace_export.stream(snapshot):
            out.write(chunk)
            h.update(chunk)
            size += len(chunk)
    durable.replace(tmp, spool)
    return {"sha256": h.hexdigest(), "size": size, "chunk_size": CHUNK_BYTES, "id": "", "projects": snapshot.project_count,
            "files": snapshot.file_count, "filename": f"opentakeoff-workspace-{datetime.now().strftime('%Y%m%d-%H%M%S')}.zip"}


def _json(r) -> dict:
    try:
        d = r.json()
        return d if isinstance(d, dict) else {}
    except ValueError:
        return {}


def _err(r) -> tuple[str, str]:
    """(code, message) of a platform error response."""
    e = _json(r).get("error")
    return (str(e.get("code") or ""), str(e.get("message") or "")) if isinstance(e, dict) else ("", "")


def _refusal(r, up: dict | None = None) -> Exception:
    """The error for a platform answer that was not a success, in the person's words (raise it)."""
    code, message = _err(r)
    st = r.status_code
    if st == 403 and code == "not_added":
        return kentucky_ai.PaidFeatureLocked(FEATURE, signed_in=True)
    if st == 403 and code == "read_only":
        return CloudBackupError("read_only", "Your Cloud Backup was cancelled, so it only lists and downloads now. "
                                             "Download your backups; nothing new is uploaded.", retry=False)
    if st == 403 and code == "not_admin":
        return CloudBackupError("not_admin", "Backups are managed by your company admins.", retry=False)
    if st in (403, 409) and code in ("terms_required", "terms_not_accepted"):
        import ka_terms
        ka_terms.platform_refused()
        return CloudBackupError("terms_required", "Agree to the updated Kentucky AI Terms of Service and Privacy Policy to keep "
                                                  "syncing this workspace.", retry=False)
    if st == 402:
        why = ("Your company's monthly spend limit on Kentucky AI is reached, so the backup waits."
               if code == "spend_limit" else "Your card on Kentucky AI failed, so the backup waits.")
        return CloudBackupError(code or "payment_required", why + " It tries again tomorrow night; Back up now tries straight away.", retry=False)
    if st == 429 and code == "too_soon":
        after = _json(r).get("retry_after_s") or ((_json(r).get("error") or {}).get("retry_after_s") if isinstance(_json(r).get("error"), dict) else None)
        return CloudBackupError("too_soon", "Your workspace synced a few minutes ago. The next sync goes shortly.", retry=True,
                                retry_after=float(after or 15 * 60))
    if st == 413 and (up or {}).get("route") == SYNC_ROUTE:
        return CloudBackupError("too_large", f"This workspace ({fmt_bytes((up or {}).get('size'))}) is larger than a synced copy can "
                                             "be. Nothing was sent. Cloud Backup keeps larger workspaces; Download everything "
                                             "always works.", retry=False)
    if st == 413:
        size = fmt_bytes((up or {}).get("size"))
        return CloudBackupError("too_large", f"This backup ({size}) is over the 50 GB one Cloud Backup file can be. Nothing was sent. "
                                             "Remove very large plan files or old projects from this workspace, or use Download everything.", retry=False)
    if st == 422 and code == "sha256_mismatch":
        return CloudBackupError("checksum", "Cloud Backup checked the upload against its checksum and it did not match, so it was not "
                                            "kept. A fresh copy will be sent on the next try.")
    if st == 404:
        return CloudBackupError("not_found", "That backup is not in your Cloud Backup (any more).", retry=False)
    return CloudBackupError("upload_failed", f"Cloud Backup answered {st}{f' ({code})' if code else ''}. It will try again later.")


def _open_session(up: dict) -> int:
    """Start the upload, or find the unfinished one for this same file (the platform resumes it); returns the bytes it has."""
    feature, route = up.get("feature") or FEATURE, up.get("route") or ROUTE
    r = kentucky_ai.call(feature, "POST", route + "/" if route == SYNC_ROUTE else route,
                         json_body={"filename": up["filename"], "size": up["size"], "sha256": up["sha256"],
                                    "training_opt_in": training_enabled(), "deleted_projects": up.get("deleted_projects") or []},
                         passthrough=PASS, gate=feature == FEATURE)
    if r.status_code == 404 and route == SYNC_ROUTE:
        raise CloudBackupError("not_available", "Workspace sync isn't available on Kentucky AI yet. It tries again tomorrow "
                                                "night.", retry=False)
    if r.status_code not in (200, 201):
        raise _refusal(r, up)
    body = _json(r)
    if not body.get("id"):
        raise CloudBackupError("upload_failed", "Cloud Backup would not start the upload. It will try again later.")
    up["id"] = str(body["id"])
    up["chunk_size"] = int(body.get("chunk_size") or up.get("chunk_size") or CHUNK_BYTES)
    if body.get("state") == "complete":
        return up["size"]
    return int(body.get("received") or 0)


def _put_chunk(up: dict, start: int, data: bytes) -> dict:
    """One range of the file; returns the platform's {id, state, received}. Retried on outages; a wrong offset is answered
    by resuming where the platform says it is."""
    end = start + len(data) - 1
    last = ""
    for attempt in range(CHUNK_ATTEMPTS):
        try:
            feature, route = up.get("feature") or FEATURE, up.get("route") or ROUTE
            r = kentucky_ai.call(feature, "PUT", f"{route}/{up['id']}/content", content=data, timeout=300, passthrough=PASS,
                                 gate=feature == FEATURE,
                                 headers={"Content-Range": f"bytes {start}-{end}/{up['size']}", "Content-Type": "application/octet-stream"})
        except kentucky_ai.PaidServiceError as e:
            last = str(e)
        else:
            if r.status_code == 200:
                return _json(r)
            if r.status_code == 409:
                body = _json(r)
                got = body.get("received", (body.get("error") or {}).get("received") if isinstance(body.get("error"), dict) else None)
                return {"state": "uploading", "received": int(got if got is not None else start), "wrong_offset": True}
            raise _refusal(r, up)
        if attempt + 1 < CHUNK_ATTEMPTS:
            _sleep(1 + attempt * 2)
    raise kentucky_ai.PaidServiceError(f"the upload stopped at {fmt_bytes(start)} ({last})")


def _upload(up: dict) -> dict:
    spool = _spool_path()
    received = _open_session(up)
    _update(upload=up)
    state, resyncs = "uploading", 0
    with open(spool, "rb") as f:
        while received < up["size"]:
            f.seek(received)
            data = f.read(min(up["chunk_size"], up["size"] - received))
            if not data:
                break
            out = _put_chunk(up, received, data)
            if out.get("wrong_offset"):
                resyncs += 1
                if resyncs > 20 or int(out["received"]) == received:
                    raise CloudBackupError("upload_failed", "Cloud Backup and this computer disagree about how much was sent. It will try again later.")
                received = int(out["received"])
                continue
            received = int(out.get("received") or received + len(data))
            state = str(out.get("state") or state)
            _update(phase="uploading", progress={"sent": received, "total": up["size"]})
    if state != "complete":
        raise CloudBackupError("upload_failed", "Cloud Backup received every byte but did not mark the backup complete. It will try again later.")
    return {"id": up["id"]}


def _terms_required():
    import ka_terms
    return ka_terms.TermsRequired


def run_blocking(trigger: str = "manual") -> dict:
    """One backup, in this thread: spool (or resume the spool), upload, verify, record. Returns the new state. Never raises
    for a backup problem: the state carries the code and words the screen shows (and the retry time)."""
    if not _RUN_LOCK.acquire(blocking=False):
        return _load()
    try:
        state = _load()
        started = time.time()
        up = None
        try:
            _require_sync()                                 # signed out or Terms not accepted: nothing is read or sent
            up = state.get("upload") if isinstance(state.get("upload"), dict) else None
            spool = _spool_path()
            if up and up.get("feature", FEATURE) == FEATURE:
                kentucky_ai.require(FEATURE)               # a Cloud Backup upload resumes only while the company has it
            if not (up and spool.is_file() and spool.stat().st_size == up.get("size")):
                _update(phase="preparing", progress=None, error=None, upload=None, last_attempt={"at": started, "trigger": trigger})
                feature, route = _target()
                fp = fingerprint()
                up = _spool_zip(state)
                up["fingerprint"], up["content"], up["feature"], up["route"] = fp, content_digest(spool), feature, route
                # a project deleted here since the last upload the platform has: said explicitly, not only by its absence
                up["project_ids"] = project_ids(spool)
                before = set((state.get("last_success") or {}).get("project_ids") or [])
                up["deleted_projects"] = sorted(before - set(up["project_ids"]))
                last = _synced(state)
                if trigger != "manual" and up["content"] and up["content"] == last.get("content"):
                    # the same content as the last backup: nothing is sent again (Back up now always sends)
                    spool.unlink(missing_ok=True)
                    return _update(phase="idle", progress=None, upload=None, error=None, failures=0, retry_at=None,
                                   last_attempt={"at": started, "trigger": trigger, "ok": True, "unchanged": True},
                                   last_unchanged={"at": time.time(), "fingerprint": fp, "content": up["content"]})
                _update(upload=up)
            else:
                _update(phase="uploading", error=None, last_attempt={"at": started, "trigger": trigger, "resumed": True})
            done = _upload(up)
            spool.unlink(missing_ok=True)
            _remote_cache["value"] = None
            # what started each backup this app sent (Back up now = "manual", the schedule = "nightly"): the platform's own
            # "kind" is its retention class, set later, and a manual backup listed as "nightly" (platform e2e 2026-11-24, O9)
            triggers = dict(list((state.get("triggers") or {}).items())[-199:])
            if done.get("id"):
                triggers[str(done["id"])] = trigger
            return _update(phase="idle", progress=None, upload=None, error=None, failures=0, retry_at=None,
                           last_attempt={"at": started, "trigger": trigger, "ok": True}, triggers=triggers,
                           last_success={"at": time.time(), "id": done.get("id"), "name": up["filename"], "size": up["size"],
                                         "sha256": up["sha256"], "projects": up.get("projects"), "files": up.get("files"),
                                         "trigger": trigger, "fingerprint": up.get("fingerprint"), "content": up.get("content"),
                                         "kind": "backup" if up.get("feature", FEATURE) == FEATURE else "sync",
                                         "project_ids": up.get("project_ids")})
        except _terms_required() as e:
            # the platform has no acceptance of the current Terms from this account: nothing sent; the box shows
            return _fail(started, trigger, "terms_required", "Agree to the updated Kentucky AI Terms of Service and Privacy Policy "
                         "to keep syncing this workspace.", retry=False, keep_upload=True)
        except kentucky_ai.PaidFeatureLocked as e:
            _remote_cache["value"] = None
            _spool_path().unlink(missing_ok=True)
            return _fail(started, trigger, "locked", e.message or "Sign in to Kentucky AI to sync this workspace.", retry=False,
                         keep_upload=False)
        except kentucky_ai.PaidServiceError as e:
            return _fail(started, trigger, "unreachable",
                         f"Kentucky AI could not be reached ({e}). The backup is kept and will carry on where it stopped.", retry=True,
                         keep_upload=True)
        except CloudBackupError as e:
            if e.code == "read_only":
                _ext_cache["value"] = None            # the platform says cancelled: the next Back up now refuses up front
            # a refused payment keeps the zip only for an upload the platform had started: refused before that, nothing was sent,
            # and the next run takes the workspace as it is then (an old zip would miss everything done in between)
            keep = e.code in ("busy", "upload_failed") or (e.code in ("payment_required", "spend_limit") and bool((up or {}).get("id")))
            if not keep:
                _spool_path().unlink(missing_ok=True)
            return _fail(started, trigger, e.code, e.message, retry=e.retry, keep_upload=keep, retry_after=e.retry_after)
        except Exception as e:   # noqa: BLE001 — the app goes on; the screen says it failed
            log.exception("cloud backup failed")
            return _fail(started, trigger, "failed", f"The backup failed ({type(e).__name__}). It will try again later.", retry=True, keep_upload=True)
    finally:
        _RUN_LOCK.release()


def _fail(started: float, trigger: str, code: str, message: str, *, retry: bool, keep_upload: bool,
          retry_after: float | None = None) -> dict:
    state = _load()
    failures = int(state.get("failures") or 0) + 1
    wait = min(OFFLINE_RETRY_MAX_S if code == "unreachable" else RETRY_MAX_S, RETRY_FIRST_S * 2 ** (failures - 1))
    # a full account is not retried tonight (it would send the same file into the same wall); the next night tries again
    retry_at = time.time() + wait if retry else time.time() + 20 * 3600       # a refusal that will not change tonight: tomorrow night
    if retry_after:
        retry_at = time.time() + retry_after                                  # the platform said when (429 too_soon)
    fields = dict(phase="failed", failures=failures, retry_at=retry_at,
                  error={"code": code, "message": message, "at": time.time(), "retry_at": retry_at},
                  last_attempt={"at": started, "trigger": trigger, "ok": False})
    if not keep_upload:
        fields["upload"] = None
        fields["progress"] = None
    return _update(**fields)


def start_run(trigger: str = "manual") -> dict:
    """Begin a backup in the background and return at once. {"started": bool, "reason": ...}."""
    if hosted():
        return {"started": False, "reason": "hosted"}
    if _RUN_LOCK.locked():
        return {"started": False, "reason": "already_running"}
    _require_sync()                       # any signed-in account with accepted Terms syncs; Cloud Backup adds history
    if trigger == "manual":
        _update(retry_at=None)            # the person asking beats the wait
    threading.Thread(target=run_blocking, args=(trigger,), name="cloud-backup", daemon=True).start()
    return {"started": True}


def running() -> bool:
    return _RUN_LOCK.locked()


# ── the nightly scheduler ────────────────────────────────────────────────────

_last_seen: dict = {"fingerprint": None}     # the workspace at the scheduler's previous look (quiet = unchanged since)


def _online() -> bool:
    return kentucky_link.credential()[1] == "account"


def tick(now: datetime | None = None) -> str:
    """One look at whether a backup is due. Returns what it did (for tests and logs). Asks the platform nothing unless the
    company has signed in: a free, signed-out app makes no call at all; sync turned off makes no call either."""
    if hosted() or running():
        return "skipped"
    if not kentucky_ai.signed_in_now():
        return "signed_out"
    state = _load()
    if not sync_enabled(state):
        return "off"
    if not sync_allowed():
        return "terms"                    # the Terms box comes first (ka_terms.py)
    if not state.get("notice_shown"):
        return "awaiting_notice"          # the one-time notice comes first (SyncNotice.jsx)
    send_training_preference()            # a change that could not go when it was made
    interrupted = state.get("phase") in ("preparing", "uploading", "verifying") and not running()
    if interrupted and _spool_path().is_file():
        start_run("resume")
        return "resumed"
    if (state.get("error") or {}).get("code") == "unreachable" and state.get("retry_at") and _online():
        state = _update(retry_at=None)    # back online: the queued upload goes now, not after its wait
    if is_due(state, now):
        start_run("nightly")
        return "started"
    fp = fingerprint()
    quiet, _last_seen["fingerprint"] = fp == _last_seen["fingerprint"], fp
    last = _synced(state)
    waiting = bool(state.get("retry_at")) and time.time() < state["retry_at"]
    if fp != last.get("fingerprint") and quiet and not waiting and time.time() - float(last.get("at") or 0) >= CHANGE_GAP_S:
        start_run("changes")
        return "changes"
    return "idle"


_scheduler: threading.Thread | None = None
_last_tick: float | None = None          # when the scheduler last looked (next_run_at: the next look is TICK_S after it)


def start_scheduler() -> None:
    global _scheduler
    if _scheduler is not None and _scheduler.is_alive():
        return

    def loop():
        global _last_tick
        while True:
            _last_tick = time.time()
            try:
                tick()
            except Exception:   # noqa: BLE001 — a scheduler hiccup must never reach the app
                log.exception("cloud backup tick failed")
            _sleep(TICK_S)

    _scheduler = threading.Thread(target=loop, name="cloud-backup-scheduler", daemon=True)
    _scheduler.start()


# ── what the screen shows, and the restore side ──────────────────────────────

def extension_info(*, fresh: bool = False) -> dict | None:
    """The company's Cloud Backup as the platform describes it (state active | read_only | deleted, price, storage), or None
    when signed out or Kentucky AI cannot be reached. Asked only when signed in; cached a minute."""
    if not kentucky_ai.signed_in_now():
        return None
    now = time.time()
    if not fresh and _ext_cache["value"] is not None and now - _ext_cache["at"] < 60:
        return _ext_cache["value"]
    try:
        r = kentucky_ai.call(FEATURE, "GET", "/extensions/cloud-backup/", timeout=20, gate=False, passthrough=PASS)
    except (kentucky_ai.PaidFeatureLocked, kentucky_ai.PaidServiceError):
        return None
    info = _json(r) if r.status_code == 200 else None
    _ext_cache.update(at=now, value=info)
    return info


def mode(*, fresh: bool = False) -> str:
    """"active" (nightly + Back up now + restore), "read_only" (cancelled: list and download only), "deleted" or "locked"."""
    v = kentucky_ai.me()
    info = extension_info(fresh=fresh) if v["signed_in"] else None
    state = (info or {}).get("state")
    if state in ("read_only", "deleted"):       # the platform may keep listing a cancelled add-on: its own state decides
        return state
    return "active" if v["features"].get(FEATURE) else "locked"


def _uploader(who, me: str) -> dict | None:
    """Whose app uploaded a backup (the platform keeps each person's): {"name", "you"}; None for an older backup the platform
    names no one for. The owner's restore list holds teammates' backups too (app e2e 2026-11-25)."""
    if not isinstance(who, dict) or not (who.get("name") or who.get("email")):
        return None
    email = str(who.get("email") or "").strip().lower()
    return {"name": str(who.get("name") or who.get("email")), "you": bool(me) and email == me}


def list_backups(*, fresh: bool = False, gate: bool = True) -> dict:
    """The company's backups on the platform, newest first, with storage used against what is included. Cached half a minute.
    Owners/admins only: anyone else gets CloudBackupError("not_admin")."""
    now = time.time()
    if not fresh and _remote_cache["value"] is not None and now - _remote_cache["at"] < 30:
        return _remote_cache["value"]
    r = kentucky_ai.call(FEATURE, "GET", ROUTE, timeout=30, gate=gate, passthrough=PASS)
    if r.status_code != 200:
        raise _refusal(r)
    body = _json(r)
    st = body.get("storage") if isinstance(body.get("storage"), dict) else {}
    triggers = _load().get("triggers") or {}
    me = (kentucky_ai.me().get("account") or {}).get("email", "").strip().lower()
    # kind: the platform's retention class (nightly | monthly), None until it sets one; trigger: what started it, when this
    # app sent it (manual | nightly), else None
    rows = [{"id": b["id"], "name": b.get("filename") or b["id"], "size": int(b.get("size") or 0), "sha256": b.get("sha256") or "",
             "created": b.get("completed_at") or b.get("created_at") or "", "kind": b.get("kind") or None,
             "trigger": triggers.get(str(b["id"])), "by": _uploader(b.get("uploaded_by"), me)}
            for b in body.get("data") or [] if isinstance(b, dict) and b.get("id") and b.get("state", "complete") == "complete"]
    used, included = int(st.get("used_bytes") or 0), int(st.get("included_bytes") or 0)
    over = max(0, used - included) if included else 0
    block = 25 * GB
    out = {"backups": rows, "usage": {"used_bytes": used, "quota_bytes": included, "state": st.get("state") or "",
                                      "deletes_at": st.get("deletes_at"), "over_bytes": over,
                                      "extra_usd": -(-over // block) if over else 0}}      # $1 per started 25 GB over what is included
    _remote_cache.update(at=now, value=out)
    return out


def _read_only_message(deletes_at) -> str:
    return ("Your Cloud Backup was cancelled." + (f" Download your backups before {deletes_at[:10]}." if deletes_at else
            " Download your backups soon.") + " It lists and downloads only; nothing new is uploaded.")


def status() -> dict:
    """GET /api/workspace/cloud-backup: offered always (locked says so in words), the state when it is on."""
    if hosted():
        return {"available": False, "reason": "hosted", "message": "This workspace is hosted: its backups are kept by the operator."}
    m = mode(fresh=True)                  # the screen is being looked at: ask the platform afresh (it may have just changed)
    info = extension_info() if m != "locked" or kentucky_ai.signed_in_now() else None
    price = "$4 per company per month for 50 GB"
    if info and info.get("price_month_usd") is not None and info.get("included_bytes"):
        gb = float(info["included_bytes"]) / GB
        price = f"${float(info['price_month_usd']):g} per company per month for {gb:g} GB"
    state = _load()
    syncing = sync_allowed()
    sync = {"available": syncing, "enabled": sync_enabled(state), "notice_shown": bool(state.get("notice_shown")),
            "training": training_enabled(state), "training_pending": bool(state.get("training_pending"))}
    progress = {"running": running(), "phase": state.get("phase") or "idle", "progress": state.get("progress"),
                "last_success": state.get("last_success"), "last_attempt": state.get("last_attempt"), "error": state.get("error"),
                "last_unchanged": state.get("last_unchanged"), "next_run": None, "next_run_soon": False, "nightly_hour": NIGHTLY_HOUR}
    if syncing and not running():
        nxt, soon = next_run_at(state)
        progress["next_run"], progress["next_run_soon"] = nxt.isoformat(), soon
    if state.get("retry_at"):
        progress["retry_at"] = state["retry_at"]
    if m in ("locked", "deleted"):
        # no Cloud Backup add-on: the workspace still syncs to the account (its latest copy), history is the add-on's
        detail = kentucky_ai.PaidFeatureLocked(FEATURE, signed_in=kentucky_ai.signed_in_now()).detail("/settings#ai")
        if m == "deleted":
            detail["message"] = "Your Cloud Backup ended and its backups were deleted. Add it again to start new backups. " + detail["message"]
        out = {"available": True, "active": False, "mode": m, "locked": detail, "price": price, "sync": sync, **progress}
        if syncing:
            try:
                out["latest"] = latest_sync()
            except CloudBackupError as e:
                out["latest_error"] = e.message
        return out
    out = {"available": True, "active": m == "active", "mode": m, "price": price, "sync": sync, **progress}
    if not running() and m == "active":
        nxt, soon = next_run_at(state)
        out["next_run"], out["next_run_soon"] = nxt.isoformat(), soon
    if state.get("retry_at"):
        out["retry_at"] = state["retry_at"]
    try:
        out["remote"] = list_backups(gate=(m == "active"))
        if out["remote"]["usage"].get("state") == "read_only" and m == "active":
            out["mode"], out["active"] = "read_only", False
    except CloudBackupError as e:
        if e.code == "not_admin":
            out["managed_by_admins"] = True              # any member's app uploads; only owners/admins see and restore backups
        else:
            out["remote_error"] = e.message
    except kentucky_ai.PaidServiceError as e:
        out["remote_error"] = f"Kentucky AI could not be reached ({e}); the list will load when it can."
    except kentucky_ai.PaidFeatureLocked:
        out.update(active=False, mode="locked", locked=kentucky_ai.PaidFeatureLocked(FEATURE).detail("/settings#ai"))
    if out["mode"] == "read_only":
        deletes = ((info or {}).get("deletes_at")) or (out.get("remote") or {}).get("usage", {}).get("deletes_at")
        out["read_only_message"] = _read_only_message(deletes)
        out["deletes_at"] = deletes
    return out


def latest_sync() -> dict | None:
    """The account's latest synced copy as the platform lists it ({id, name, size, sha256, created}), or None when there is
    none yet (or the platform does not serve sync yet). Raises CloudBackupError when it cannot be asked."""
    _require_sync()
    try:
        r = kentucky_ai.call(SYNC_FEATURE, "GET", f"{SYNC_ROUTE}/latest", timeout=20, gate=False, passthrough=PASS)
    except kentucky_ai.PaidServiceError as e:
        raise CloudBackupError("unreachable", f"Kentucky AI could not be reached ({e}).") from None
    if r.status_code == 404:
        return None
    if r.status_code != 200:
        raise _refusal(r)
    b = _json(r)
    if not b.get("sha256"):
        return None
    return {"id": LATEST, "name": b.get("filename") or "workspace.zip", "size": int(b.get("size") or 0),
            "sha256": str(b.get("sha256")), "created": b.get("completed_at") or b.get("created_at") or ""}


def _listed(backup_id: str) -> dict | None:
    if backup_id == LATEST:
        return latest_sync()
    return next((b for b in list_backups(fresh=True, gate=(mode() == "active"))["backups"] if b.get("id") == backup_id), None)


def _stream(backup_id: str):
    """The platform's download of one backup, as the streaming context: gated unless the company has cancelled (then it is
    still theirs to download). The latest sync copy is free for the account."""
    if backup_id == LATEST:
        return kentucky_ai.stream(SYNC_FEATURE, f"{SYNC_ROUTE}/latest/download", gate=False)
    return kentucky_ai.stream(FEATURE, f"{ROUTE}/{backup_id}/download", gate=(mode() == "active"))


def _refused(e: kentucky_ai.PlatformRefused) -> CloudBackupError:
    if e.status == 403 and e.code == "not_admin":
        return CloudBackupError("not_admin", "Backups are managed by your company admins.", retry=False)
    if e.status == 404:
        return CloudBackupError("not_found", "That backup is not in your Cloud Backup any more. Choose another.", retry=False)
    return CloudBackupError("unreachable", f"The backup could not be downloaded ({e}). Nothing was changed; try again.")


def download(backup_id: str, dest: Path) -> dict:
    """Stream one backup to ``dest`` and check it against the size and sha256 the platform lists (and its X-Sha256 header).
    Raises CloudBackupError."""
    if not _ID.match(backup_id or ""):
        raise CloudBackupError("not_found", "That backup is not in your Cloud Backup.", retry=False)
    listed = _listed(backup_id)
    if listed is None:
        raise CloudBackupError("not_found", "That backup is not in your Cloud Backup any more. Choose another.", retry=False)
    h, size = hashlib.sha256(), 0
    try:
        with _stream(backup_id) as r, open(dest, "wb") as out:
            claimed = (r.headers.get("X-Sha256") or "").lower()
            for chunk in r.iter_bytes(1 << 20):
                out.write(chunk)
                h.update(chunk)
                size += len(chunk)
    except kentucky_ai.PlatformRefused as e:
        dest.unlink(missing_ok=True)
        raise _refused(e) from None
    except kentucky_ai.PaidServiceError as e:
        dest.unlink(missing_ok=True)
        raise CloudBackupError("unreachable", f"The backup could not be downloaded ({e}). Nothing was changed; try again.") from None
    expect = (listed.get("sha256") or "").lower()
    if (expect and h.hexdigest() != expect) or (claimed and h.hexdigest() != claimed) or (listed.get("size") and size != int(listed["size"])):
        dest.unlink(missing_ok=True)
        raise CloudBackupError("checksum", "The downloaded backup does not match its checksum, so it was not used. Nothing was changed; try again.")
    return {"id": backup_id, "size": size, "sha256": h.hexdigest(), "name": listed.get("name") or "", "created": listed.get("created") or ""}


def stream_download(backup_id: str):
    """(filename, size, iterator of bytes) for handing a backup to the browser as a download (a cancelled Cloud Backup is
    still the company's to take out). The iterator holds the platform stream open until it is read through."""
    if not _ID.match(backup_id or ""):
        raise CloudBackupError("not_found", "That backup is not in your Cloud Backup.", retry=False)
    listed = _listed(backup_id)
    if listed is None:
        raise CloudBackupError("not_found", "That backup is not in your Cloud Backup any more.", retry=False)

    def chunks():
        try:
            with _stream(backup_id) as r:
                for c in r.iter_bytes(1 << 20):
                    yield c
        except (kentucky_ai.PaidServiceError, kentucky_ai.PaidFeatureLocked):
            return

    return listed["name"], listed["size"], chunks()
