"""GET /api/workspace/export — the whole company workspace as one zip (workspace_export.py).

Company admins (a manager's own session, or the service token) and the owner seat only: the zip
holds every project and company library. Never an agent token. Works on a read-only (lapsed)
workspace too: it is a GET, and "everything is saved and downloadable" is the promise there.
"""
from __future__ import annotations

import logging
import os
import shutil
import tempfile
from pathlib import Path

from fastapi import APIRouter, File, HTTPException, Request, UploadFile
from fastapi.responses import StreamingResponse
from pydantic import BaseModel, ConfigDict, Field

import workspace_export
from deps import current_user, is_real_manager

router = APIRouter()
log = logging.getLogger("otp.workspace_export")


def may_export(request: Request) -> bool:
    if is_real_manager(request):
        return True
    user = current_user(request)
    # role "owner" is the owner seat's own session; a personal agent token has role "agent"
    return user.get("role") == "owner"


@router.get("/api/workspace/export")
def export_workspace(request: Request):
    user = current_user(request)   # signed out → 401 like every other route
    if not may_export(request):
        raise HTTPException(status_code=403, detail="Only a company admin or the owner can download the whole workspace.")
    try:
        snapshot = workspace_export.take_snapshot()
    except workspace_export.ExportBusy as error:
        raise HTTPException(status_code=409, detail=str(error)) from None
    except workspace_export.ExportError as error:
        raise HTTPException(status_code=500, detail=str(error)) from None
    except Exception as error:
        log.exception("workspace export snapshot failed")
        raise HTTPException(status_code=500, detail=f"The workspace could not be exported ({type(error).__name__}). Nothing was changed.") from None
    log.info("workspace export started by %s: %d files, %d bytes", user.get("name") or user.get("role"),
             snapshot.file_count, snapshot.byte_count)
    name = workspace_export.filename()
    headers = {
        "Content-Disposition": f'attachment; filename="{name}"',
        "Cache-Control": "no-store",
        # The size of the files going in (the zip is about this or smaller): for a progress bar.
        "X-OTP-Export-Bytes": str(snapshot.byte_count),
        "X-OTP-Export-Files": str(snapshot.file_count),
        "X-OTP-Export-Projects": str(snapshot.project_count),
        "Access-Control-Expose-Headers": "Content-Disposition, X-OTP-Export-Bytes, X-OTP-Export-Files, X-OTP-Export-Projects",
    }
    return StreamingResponse(workspace_export.stream(snapshot), media_type="application/zip", headers=headers)


# ── Restore from a backup (workspace_restore.py): the same zip, put back from Settings, never overwriting ─────────────

def _restorer(request: Request) -> dict:
    user = current_user(request)
    if not is_real_manager(request):     # a write: the read-only owner seat can download everything but not put it back
        raise HTTPException(status_code=403, detail="Only a company admin can restore a backup.")
    return user


@router.post("/api/workspace/restore/preview")
def restore_preview(request: Request, file: UploadFile = File(...)) -> dict:
    """Stage a "Download everything" zip (checked against its manifest) and say what restoring it would do. Writes nothing."""
    import workspace_restore
    _restorer(request)
    fd, tmp = tempfile.mkstemp(suffix=".zip")
    try:
        with open(fd, "wb") as out:
            shutil.copyfileobj(file.file, out, 1024 * 1024)
        return workspace_restore.preview(Path(tmp))
    except workspace_restore.RestoreError as error:
        raise HTTPException(status_code=400, detail=str(error)) from None
    finally:
        Path(tmp).unlink(missing_ok=True)


class RestoreBody(BaseModel):
    token: str = Field(max_length=64)
    projects: dict[str, str] = Field(default_factory=dict, max_length=5000)   # project id -> "restore" | "copy"
    company: list[str] = Field(default_factory=list, max_length=200)


@router.post("/api/workspace/restore/commit")
def restore_commit(body: RestoreBody, request: Request) -> dict:
    import workspace_restore
    _restorer(request)
    try:
        return workspace_restore.commit(body.token, body.projects, body.company)
    except workspace_restore.RestoreError as error:
        raise HTTPException(status_code=404, detail=str(error)) from None


@router.delete("/api/workspace/restore/{token}")
def restore_cancel(token: str, request: Request) -> dict:
    import workspace_restore
    _restorer(request)
    workspace_restore.cancel(token)
    return {"ok": True}


# ── Sync and Cloud Backup (cloud_backup.py): every signed-in account syncs its latest copy; Cloud Backup (paid) adds history ─

@router.get("/api/workspace/cloud-backup")
def cloud_backup_status(request: Request) -> dict:
    import cloud_backup
    current_user(request)
    if not may_export(request):
        raise HTTPException(status_code=403, detail="Only a company admin or the owner can see Cloud Backup.")
    return cloud_backup.status()


class SyncBody(BaseModel):
    model_config = ConfigDict(extra="forbid")
    enabled: bool


@router.get("/api/workspace/cloud-backup/sync")
def cloud_backup_sync(request: Request) -> dict:
    """Whether this workspace syncs to the Kentucky AI account, and whether the one-time notice is still to be shown."""
    import cloud_backup
    current_user(request)
    return cloud_backup.sync_view()


@router.post("/api/workspace/cloud-backup/sync")
def cloud_backup_sync_set(body: SyncBody, request: Request) -> dict:
    """Settings → AI & data: turn sync on or off (on by default)."""
    import cloud_backup
    _restorer(request)
    cloud_backup.set_sync(body.enabled)
    return cloud_backup.sync_view()


@router.post("/api/workspace/cloud-backup/training")
def cloud_backup_training_set(body: SyncBody, request: Request) -> dict:
    """Settings → AI & data: "Help improve Kentucky AI models" on or off (on by default; independent of sync). Sent to the
    platform at once, or queued until it can go."""
    import cloud_backup
    _restorer(request)
    cloud_backup.set_training(body.enabled)
    return cloud_backup.sync_view()


@router.post("/api/workspace/cloud-backup/sync/notice")
def cloud_backup_sync_notice(request: Request) -> dict:
    """The one-time notice was shown; automatic syncs may start."""
    import cloud_backup
    current_user(request)
    cloud_backup.mark_notice_shown()
    return cloud_backup.sync_view()


@router.post("/api/workspace/cloud-backup/run", status_code=202)
def cloud_backup_run(request: Request) -> dict:
    """Back up now. A locked or signed-out company gets the 402 paid_feature_locked answer; nothing is read or sent."""
    import cloud_backup
    _restorer(request)
    try:
        out = cloud_backup.start_run("manual")
    except cloud_backup.CloudBackupError as error:     # the Terms box first (ka_terms.py): said in words, nothing sent
        raise HTTPException(status_code=409, detail={"code": error.code, "message": error.message}) from None
    if not out["started"]:
        raise HTTPException(status_code=409 if out["reason"] == "already_running" else 400,
                            detail="A backup is already running." if out["reason"] == "already_running"
                            else "This workspace is hosted: its backups are kept by the operator.")
    return out


class CloudRestoreBody(BaseModel):
    backup_id: str = Field(max_length=64)


@router.post("/api/workspace/restore/preview-cloud")
def restore_preview_cloud(body: CloudRestoreBody, request: Request) -> dict:
    """The same preview as a file, from one of the company's Cloud Backups (downloaded, checksum-checked, then staged)."""
    import cloud_backup
    import workspace_restore
    _restorer(request)
    fd, tmp = tempfile.mkstemp(suffix=".zip")
    os.close(fd)
    try:
        info = cloud_backup.download(body.backup_id, Path(tmp))
        out = workspace_restore.preview(Path(tmp))
        out["source"] = {"kind": "cloud", **info}
        return out
    except cloud_backup.CloudBackupError as error:
        raise HTTPException(status_code={"not_found": 404, "unreachable": 502, "not_admin": 403}.get(error.code, 400),
                            detail=error.message) from None
    except workspace_restore.RestoreError as error:
        raise HTTPException(status_code=400, detail=str(error)) from None
    finally:
        Path(tmp).unlink(missing_ok=True)


@router.get("/api/workspace/cloud-backup/{backup_id}/download")
def cloud_backup_download(backup_id: str, request: Request):
    """Hand one of the company's Cloud Backups to the browser (also after Cloud Backup is cancelled: it is still theirs)."""
    import cloud_backup
    _restorer(request)
    try:
        name, size, chunks = cloud_backup.stream_download(backup_id)
    except cloud_backup.CloudBackupError as error:
        raise HTTPException(status_code={"not_found": 404, "unreachable": 502, "not_admin": 403}.get(error.code, 400),
                            detail=error.message) from None
    safe = "".join(ch for ch in name if ch.isalnum() or ch in "._- ") or "backup.zip"
    return StreamingResponse(chunks, media_type="application/zip",
                             headers={"Content-Disposition": f'attachment; filename="{safe}"', "Content-Length": str(size), "Cache-Control": "no-store"})
