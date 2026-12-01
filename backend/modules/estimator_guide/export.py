"""Freeze an immutable, auditable version of a project's guide.

Each export writes workspace/projects/{id}/versions/v{N}/ (model.json +
self-contained guide.html) and commits the workspace git repo. The versioned
JSON history + commits ARE the audit trail (no separate ledger).
"""
from __future__ import annotations

from collab import workspace as shared_workspace

import json
import subprocess
import tempfile
from datetime import datetime, timezone
from pathlib import Path

import store
from project_lock import project_write_lock
import config
from modules.estimator_guide import pipeline
from modules.estimator_guide.export_html import render_guide_html


def _html_to_pdf(html_path: Path, pdf_path: Path) -> bool:
    from pdf_render import html_to_pdf
    return html_to_pdf(html_path, pdf_path)


def _workspace() -> Path:
    """The workspace as it is NOW (config.WORKSPACE_DIR, read at call time: a test's isolated workspace reaches here;
    an import-time copy kept the default <repo>/workspace and its freezes committed into the source repository)."""
    return Path(config.WORKSPACE_DIR)


def _git(*args: str, timeout: int = 30, cwd: Path | None = None) -> subprocess.CompletedProcess:
    return subprocess.run(["git", "-C", str(cwd or _workspace()), *args], capture_output=True, text=True, timeout=timeout)


def _toplevel(path: Path) -> Path | None:
    try:
        out = _git("rev-parse", "--show-toplevel", cwd=path)
    except (OSError, subprocess.SubprocessError):
        return None
    return Path(out.stdout.strip()).resolve() if out.returncode == 0 and out.stdout.strip() else None


def _inside_source_tree() -> bool:
    """The workspace sits in the app's own source repository (the default <repo>/workspace is gitignored inside it):
    `git add -A` there would stage every pending change of the checkout and commit it as "OpenTakeoff"."""
    ws = _workspace()
    if not ws.exists():
        return False
    source = _toplevel(Path(__file__).resolve().parent)
    return source is not None and _toplevel(ws) == source


def _git_enabled() -> bool:
    """The version freeze commits the workspace when git is there to do it; git is optional (the versioned
    files are the record either way, and git_commit is then ""). The local desktop app (OTP_LOCAL=1) commits only
    a workspace that is its own repository, never a repository that happens to enclose the person's folder."""
    import shutil
    import local_mode
    if shutil.which("git") is None:
        return False
    return not local_mode.enabled() or (_workspace() / ".git").exists()


def _git_commit(message: str) -> str:
    if not _git_enabled():
        return ""
    if _inside_source_tree():
        import logging
        logging.getLogger("spline").warning("version freeze: not committing, the workspace %s is inside the app's own "
                                            "source repository (give it its own repository or move it)", _workspace())
        return ""
    try:
        _git("add", "-A")
        ident = ("opentakeoff@kentucky-ai.com", "OpenTakeoff")
        _git("-c", f"user.email={ident[0]}", "-c", f"user.name={ident[1]}",
             "commit", "-m", message, "--allow-empty")
        return _git("rev-parse", "--short", "HEAD").stdout.strip()
    except Exception:
        return ""


def freeze_version(project_id: str, by: str = "system", base_rev: int | None = None) -> dict:
    with project_write_lock(project_id):
        pipeline.check_model_revision(project_id, base_rev)
        model = pipeline.load_model(project_id)
        if model is None:
            raise RuntimeError("no model — generate the guide first")
        record = store.get_project(project_id) or {}

        prev = record.get("latest_version") or 0
        version = prev + 1
        model.audit.prior_version = prev or None
        model.audit.version = version

        # Render/serialize before publishing a version or advancing project status.
        guide = render_guide_html(model, record)
        payload = json.dumps(model.model_dump(by_alias=True), indent=2)
        vroot = store.PROJECTS_DIR / project_id / "versions"
        vroot.mkdir(parents=True, exist_ok=True)
        vdir = vroot / f"v{version}"
        with tempfile.TemporaryDirectory(dir=vroot) as tmp:
            staged = Path(tmp) / "version"
            staged.mkdir()
            (staged / "guide.html").write_text(guide)
            (staged / "model.json").write_text(payload)
            pdf_ok = _html_to_pdf(staged / "guide.html", staged / "guide.pdf")
            if model.suggestions.strip():
                log_suggestion(project_id, f"v{version}", model.suggestions)
            staged.rename(vdir)
        if shared_workspace.enabled():
            # Replica mode: publish the version files to the shared workspace as well as this replica's disk.
            for name in ("guide.html", "model.json", "guide.pdf"):
                if (vdir / name).exists():
                    shared_workspace.write_bytes(vdir / name, (vdir / name).read_bytes(), replace=True)

        commit = _git_commit(f"{project_id} v{version} — {record.get('name', '')}")
        model.audit.git_commit = commit
        shared_workspace.write_bytes(vdir / "model.json", json.dumps(model.model_dump(by_alias=True), indent=2).encode(), replace=True)
        pipeline.save_model(project_id, model, by=by)
        updates = {"latest_version": version}
        if record.get("status", "intake") in {"intake", "parsed", "in_review", "exported"}:
            updates["status"] = "exported"
        store.update_project(project_id, **updates)

        return {"version": version, "git_commit": commit, "guide": f"versions/v{version}/guide.html", "pdf": pdf_ok}


def log_suggestion(project_id: str, version: str, text: str) -> None:
    """Append one estimator suggestion to the central workspace/suggestions.log for
    team review. Called both on export and immediately on submit (idempotency isn't
    needed — repeated identical lines are harmless signal). No-op on empty text."""
    if not (text or "").strip():
        return
    _workspace().mkdir(parents=True, exist_ok=True)
    line = f"{datetime.now(timezone.utc).isoformat()}\t{project_id}\t{version}\t{text.replace(chr(10), ' ').strip()}\n"
    with shared_workspace.event_writer(_workspace() / "suggestions.log") as fh:
        fh.write(line)


def list_versions(project_id: str) -> list[dict]:
    vroot = store.PROJECTS_DIR / project_id / "versions"
    if shared_workspace.enabled(): shared_workspace.hydrate(vroot)
    if not vroot.exists():
        return []
    out: list[dict] = []
    for vdir in vroot.iterdir():
        mf = vdir / "model.json"
        if not (vdir.is_dir() and mf.exists()):
            continue
        try:
            d = json.loads(mf.read_text())
        except json.JSONDecodeError:
            continue
        audit = d.get("audit", {})
        out.append({
            "version": audit.get("version"),
            "git_commit": audit.get("git_commit", ""),
            "generated_at": d.get("generated_at", ""),
            "decisions": len(audit.get("decisions", [])),
            "scope": len(d.get("scope_items", [])),
            "risks": len(d.get("risks", [])),
            "rfis": len(d.get("rfis", [])),
            "has_pdf": (vdir / "guide.pdf").exists(),
        })
    out.sort(key=lambda r: (r["version"] or 0), reverse=True)
    return out
