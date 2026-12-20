"""Where a Library assembly is used, and bringing those conditions up to its current version.

A condition priced with a company assembly carries a copy of its build-up (frontend/src/lib/assemblies.js assemblyPatch:
``assembly_id``, ``assembly_rev`` and the rows). Editing the assembly in the Library changes the template, not those
copies (live test 2026-12: a stud factor 0.10 -> 0.12 was saved and no project moved). Saving now says how many projects
and conditions use it, and ``update_all`` re-applies it to each of them through the SAME assemblyPatch the condition
panel's Apply assembly runs (mcp/scripts/engine_cli.mjs ``assembly-patch``: one engine, never a Python copy), then
re-sends the takeoff so the estimate follows. A submitted bid (status submitted / won / lost, or a submitted date) is
never moved: it is skipped and named.
"""
from __future__ import annotations

import json
import logging
import subprocess

from fastapi import HTTPException

import company_library as lib
import store

log = logging.getLogger(__name__)


def _linked(conditions, assembly_id: str) -> list[dict]:
    return [c for c in conditions or [] if isinstance(c, dict) and c.get("assembly_id") == assembly_id]


def _revision(template: dict) -> int:
    return int(template.get("revision") or 1)


def _stale(condition: dict, revision: int) -> bool:
    return int(condition.get("assembly_rev") or 1) < revision


def _projects():
    for rec in store.list_projects():
        pid = rec.get("id")
        if pid and store.is_safe_id(pid):
            yield pid, rec


def _annotations(pid: str) -> dict | None:
    import main
    try:
        return main._read_annotations(pid)
    except HTTPException:   # an unreadable takeoff is left as found; it is not counted as using anything
        log.warning("assembly uses: annotations of %s could not be read", pid)
        return None


def uses(assembly_id: str) -> dict:
    """{projects, conditions, stale, locked_projects, revision, by_project: [...]} for one assembly."""
    from modules.estimator_guide import pipeline
    template = lib.get_template("assembly", assembly_id)
    revision = _revision(template)
    by_project = []
    for pid, rec in _projects():
        ann = _annotations(pid)
        linked = _linked((ann or {}).get("conditions"), assembly_id)
        if not linked:
            continue
        by_project.append({"project_id": pid, "name": rec.get("name") or pid, "conditions": len(linked),
                           "stale": sum(_stale(c, revision) for c in linked), "locked": pipeline.bid_is_locked(rec)})
    return {"assembly_id": assembly_id, "revision": revision, "projects": len(by_project),
            "conditions": sum(p["conditions"] for p in by_project), "stale": sum(p["stale"] for p in by_project),
            "locked_projects": sum(p["locked"] for p in by_project), "by_project": by_project}


def patches(pairs: list[tuple[dict, dict]]) -> list[dict]:
    """[{patch} | {error}] per (condition, assembly): the condition panel's assemblyPatch, run by the shared engine CLI."""
    if not pairs:
        return []
    import main
    node = main._node_bin()
    if not node:
        raise HTTPException(503, "Updating conditions needs the shared assembly engine (Node), which is not installed here.")
    result = None
    try:
        result = subprocess.run([node, str(main._ENGINE_CLI), "assembly-patch"],
                                input=json.dumps({"items": [{"condition": c, "assembly": a} for c, a in pairs]}, allow_nan=False),
                                capture_output=True, text=True, timeout=20 + len(pairs) / 200)
        reply = json.loads(result.stdout)
        out = reply["results"]
        if result.returncode or not reply.get("ok") or len(out) != len(pairs):
            raise ValueError("incomplete assembly patches")
        return out
    except (OSError, ValueError, KeyError, subprocess.TimeoutExpired) as error:
        err = (getattr(result, "stderr", "") or "").strip().splitlines()
        log.warning("assembly patch engine failed: %s %s", type(error).__name__, (err[-1] if err else "")[:300])
        raise HTTPException(503, "The assembly could not be re-applied; no condition was changed.") from error


def update_all(assembly_id: str, user: dict) -> dict:
    """Re-apply the assembly to every condition that uses it, in every project whose bid has not gone out."""
    import main
    from modules.estimator_guide import pipeline
    from project_lock import project_write_lock
    template = lib.get_template("assembly", assembly_id)
    if not template.get("components"):
        raise HTTPException(422, "this assembly has no components to apply")
    updated, skipped, failed = [], [], []
    for pid, rec in _projects():
        ann = _annotations(pid)
        if not _linked((ann or {}).get("conditions"), assembly_id):
            continue
        name = rec.get("name") or pid
        if pipeline.bid_is_locked(rec):
            skipped.append({"project_id": pid, "name": name, "reason": "bid_locked",
                            "message": "Submitted bid — its estimate is not changed."})
            continue
        with main._annotation_mutation(pid):
            ann = main._read_annotations(pid)
            linked = _linked(ann.get("conditions"), assembly_id)
            results = patches([(c, template) for c in linked])
            done = []
            for cond, res in zip(linked, results):
                if res.get("error"):
                    failed.append({"project_id": pid, "name": name, "condition": cond.get("finish_tag") or cond.get("id"),
                                   "message": res["error"]})
                    continue
                cond.update(res["patch"])
                done.append(cond)
            if done:
                main._write_annotations(pid, ann)
        if not done:
            continue
        refreshed = False
        if pipeline.load_model(pid) is not None:
            try:
                with project_write_lock(pid):
                    main._commit_annotations(pid, None, {}, {}, user=user)
                refreshed = True
            except HTTPException as error:
                log.warning("assembly update: estimate of %s not refreshed (%s)", pid, error.status_code)
        updated.append({"project_id": pid, "name": name, "conditions": len(done), "estimate_refreshed": refreshed})
    return {"assembly_id": assembly_id, "revision": _revision(template),
            "updated_projects": len(updated), "updated_conditions": sum(u["conditions"] for u in updated),
            "updated": updated, "skipped": skipped, "failed": failed}
