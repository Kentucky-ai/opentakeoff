"""Restore from a backup, inside the running app: a "Download everything" zip (workspace_export.py) put back without a command line.

Two steps, like the project import. PREVIEW stages the upload (every file's size and sha256 checked against the zip's
manifest, by the same code ``scripts/workspace_import.py`` uses) and says what is in it: each project, whether this
workspace already has that project, and the company data (settings, libraries, contacts, inbox…). Nothing is written to the
workspace. COMMIT puts back what the person picked, and NEVER overwrites:

  * a project whose id this workspace does not have comes back as it was;
  * a project it already has is skipped, or, if the person chooses, restored as a COPY under a new id and a name ending
    "(restored copy)";
  * a company file or folder is restored only when this workspace has none of its own; one it has is kept as it is and listed.

Seats and their passwords are not restored (the export removes the password hashes): people are added in Team. Hosted
workspaces (Postgres) are restored by the operator; this is the local app's route.
"""
from __future__ import annotations

import json
import logging
import os
import re
import shutil
import time
import uuid
from pathlib import Path

import config
import workspace_export

# Staging from earlier versions predates import-path validation. Require a new preview.
_STAGED_WS = "validated-ws-v2"
_TOKEN = re.compile(r"^[a-f0-9]{32}$")
_STAGE_TTL_S = 6 * 3600
# top-level entries that are never company data to restore: seats, bookkeeping, staging, projects themselves
_NOT_COMPANY = {"projects", "otp_users.json", "folder_backup.json", ".workspace_import.json", "import_staging", "restore_staging", ".export-staging"}
log = logging.getLogger(__name__)
COPY_SUFFIX = " (restored copy)"


class RestoreError(ValueError):
    """Said to the person as it is."""


def stage_root() -> Path:
    return Path(config.WORKSPACE_DIR) / "restore_staging"


def gc() -> None:
    now = time.time()
    root = stage_root()
    for d in root.iterdir() if root.is_dir() else []:
        try:
            if now - d.stat().st_mtime > _STAGE_TTL_S:
                shutil.rmtree(d, ignore_errors=True)
        except OSError:
            continue


def staged(token: str) -> Path:
    if not _TOKEN.match(token or "") or not (stage_root() / token / _STAGED_WS).is_dir():
        raise RestoreError("That restore has expired. Choose the backup again.")
    return stage_root() / token / _STAGED_WS


def _read_json(path: Path):
    try:
        return json.loads(path.read_text())
    except (OSError, ValueError):
        return None


def _project_rows(ws: Path, have: set[str]) -> list[dict]:
    rows = []
    for d in sorted((ws / "projects").iterdir()) if (ws / "projects").is_dir() else []:
        rec = _read_json(d / "project.json")
        if not d.is_dir() or not isinstance(rec, dict):
            continue
        sources = [f for f in rec.get("source_files") or [] if isinstance(f, dict)]
        rows.append({"id": d.name, "name": str(rec.get("name") or d.name), "gc": str(rec.get("gc") or ""),
                     "plans": sum(1 for f in sources if f.get("kind") != "attachment"), "updated_at": rec.get("updated_at") or "",
                     "archived": bool(rec.get("archived")), "has_estimate": (d / "model.json").is_file(),
                     "exists_here": d.name in have})
    return rows


def _company_rows(ws: Path, current: Path) -> list[dict]:
    rows = []
    for p in sorted(ws.iterdir()):
        if (p.name.casefold() in _NOT_COMPANY or p.name.startswith((".index_cache", "..")) or p.name == ".reading"
                or workspace_export.excluded_reason(p.name, is_dir=p.is_dir())):
            continue          # caches the app rebuilds
        rows.append({"name": p.name, "kind": "folder" if p.is_dir() else "file", "exists_here": (current / p.name).exists()})
    return rows


def preview(zip_path: Path) -> dict:
    """Stage and verify the upload; say what it holds. Nothing is written to the workspace itself."""
    from collab.config import enabled
    if enabled():
        raise RestoreError("This workspace is hosted: its backups are restored by the operator, not from Settings.")
    gc()
    token = uuid.uuid4().hex
    dest = stage_root() / token
    try:
        summary = workspace_export.import_export(zip_path, dest / _STAGED_WS)
    except OSError:
        log.warning("Could not stage the workspace backup", exc_info=True)
        shutil.rmtree(dest, ignore_errors=True)
        raise RestoreError("Couldn't read this backup. Check disk space and folder permissions.") from None
    except (workspace_export.WorkspaceImportError, ValueError, KeyError) as e:
        shutil.rmtree(dest, ignore_errors=True)
        raise RestoreError(f"Couldn't read this backup: {e}") from None
    except Exception:
        shutil.rmtree(dest, ignore_errors=True)
        raise RestoreError("Couldn't read this backup: it is not a complete \"Download everything\" zip.") from None
    ws = dest / _STAGED_WS
    current = Path(config.WORKSPACE_DIR)
    have = {p.name for p in (current / "projects").iterdir()} if (current / "projects").is_dir() else set()
    return {"token": token, "created": summary.get("export_created"), "files": summary.get("files"), "bytes": summary.get("bytes"),
            "skipped_files": summary.get("discarded_host_settings", []),
            "projects": _project_rows(ws, have), "company": _company_rows(ws, current)}


def cancel(token: str) -> None:
    if _TOKEN.match(token or ""):
        shutil.rmtree(stage_root() / token, ignore_errors=True)


_RESTORE_IO_ERROR = "Couldn't restore this item. Check available disk space and folder permissions, then try again."


def _copy_tree_atomic(src: Path, dest: Path, staging: Path, *, ignore=None, before_replace=None) -> None:
    """Keep unfinished copies under the restore token, outside projects and exports, until the final move."""
    tmp = staging / f"{uuid.uuid4().hex}.tmp"
    try:
        shutil.copytree(src, tmp, ignore=ignore)
        if before_replace is not None:
            before_replace(tmp)
        os.replace(tmp, dest)
    except BaseException:
        shutil.rmtree(tmp, ignore_errors=True)
        raise


def _copy_file_atomic(src: Path, dest: Path, staging: Path) -> None:
    tmp = staging / f"{uuid.uuid4().hex}.tmp"
    try:
        shutil.copy2(src, tmp)
        os.replace(tmp, dest)
    except BaseException:
        tmp.unlink(missing_ok=True)
        raise


def _copy_as_new(src: Path, name: str, rec: dict, staging: Path) -> Path:
    import store
    new_id = store.new_id(name)
    dest = Path(store.PROJECTS_DIR) / new_id
    rec = {**rec, "id": new_id, "name": (name[:200 - len(COPY_SUFFIX)] + COPY_SUFFIX)}
    rec.pop("share_token", None)

    def _write_meta(tmp: Path) -> None:
        (tmp / "project.json").write_text(json.dumps(rec, indent=2))

    _copy_tree_atomic(src, dest, staging, ignore=shutil.ignore_patterns("index", "*.lock", "*.tmp"), before_replace=_write_meta)
    import main
    import metering
    doc = _read_json(main._ann_path(new_id))
    if isinstance(doc, dict):
        # the copy's takeoff is stamped with ITS id through the one write seam (the revision moves on, nothing else changes);
        # putting a project's own takeoff back lands no new AI work
        with main.project_write_lock(new_id), main._ANN_LOCK, metering.exempt("archive import"):
            main._write_annotations(new_id, doc)
    return dest


def commit(token: str, projects: dict[str, str], company: list[str]) -> dict:
    """``projects``: {project id in the backup: "restore" | "copy"} (anything else is skipped); ``company``: the company
    entries to restore (only those this workspace lacks). Returns what was done, per item."""
    import store
    ws = staged(token)
    current = Path(config.WORKSPACE_DIR)
    proj_dir = Path(store.PROJECTS_DIR)
    proj_dir.mkdir(parents=True, exist_ok=True)
    results = []
    for pid, mode in projects.items():
        src = ws / "projects" / pid
        rec = _read_json(src / "project.json") if store.is_safe_id(pid) and src.is_dir() else None
        if not isinstance(rec, dict):
            results.append({"id": pid, "ok": False, "action": "skipped", "error": "That project is not in the backup."})
            continue
        name = str(rec.get("name") or pid)
        exists = (proj_dir / pid).exists()
        try:
            if mode == "copy":
                dest = _copy_as_new(src, name, rec, ws.parent)
                results.append({"id": pid, "ok": True, "action": "copied", "project_id": dest.name, "name": json.loads(
                    (dest / "project.json").read_text())["name"]})
            elif mode == "restore" and not exists:
                _copy_tree_atomic(src, proj_dir / pid, ws.parent, ignore=shutil.ignore_patterns("*.lock", "*.tmp"))
                results.append({"id": pid, "ok": True, "action": "restored", "project_id": pid, "name": name})
            elif mode == "restore":
                results.append({"id": pid, "ok": False, "action": "kept yours", "name": name,
                                "error": "This workspace already has that project; it was not touched. Restore it as a copy to have both."})
            else:
                results.append({"id": pid, "ok": True, "action": "skipped", "name": name})
        except OSError:
            log.warning("Could not restore project", exc_info=True)
            results.append({"id": pid, "ok": False, "action": "failed", "name": name, "error": _RESTORE_IO_ERROR})
    company_results = []
    allowed_company = {row["name"] for row in _company_rows(ws, current)}
    for entry in company:
        if entry not in allowed_company:
            company_results.append({"name": entry, "ok": False, "action": "skipped"})
            continue
        src = ws / entry
        if not src.exists():
            company_results.append({"name": entry, "ok": False, "action": "skipped", "error": "Not in the backup."})
        elif (current / entry).exists():
            company_results.append({"name": entry, "ok": False, "action": "kept yours",
                                    "error": "This workspace already has its own; it was not touched."})
        else:
            try:
                if src.is_dir():
                    _copy_tree_atomic(src, current / entry, ws.parent)
                else:
                    _copy_file_atomic(src, current / entry, ws.parent)
                company_results.append({"name": entry, "ok": True, "action": "restored"})
            except OSError:
                log.warning("Could not restore company data", exc_info=True)
                company_results.append({"name": entry, "ok": False, "action": "failed", "error": _RESTORE_IO_ERROR})
    cancel(token)
    return {"projects": results, "company": company_results}
