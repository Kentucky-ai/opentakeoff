"""Persist all measured dependencies as one revision, including mixed trades."""
from fastapi import HTTPException


def persist(project_id, ann, linked, regional, flooring, authored):
    if not (linked or regional or flooring or authored):
        return
    import main
    from agent_runtime import candidates
    current = main._read_annotations(project_id)
    if current.get('rev') != ann.get('rev'):
        raise HTTPException(409, 'The takeoff changed during measurement; refresh before saving the estimate')
    dependencies = [*regional.values(), *flooring.values(), *((linked or {}).get('dependencies') or {}).values()]
    for dep in dependencies:
        if candidates.snapshot(project_id, dep['sheet_id'], current) != dep:
            raise HTTPException(409, 'Source or calibration changed during measurement; no updated scope was published')
    for record in authored.values():
        for ref in record.source_refs:
            dep = candidates.snapshot(project_id, ref.sheet_id, {'sheets': [{'sheet_id': ref.sheet_id}]})
            if dep['source_hash'] != ref.sha256:
                raise HTTPException(409, 'Wall source or cited requirements changed during calculation; no updated scope was published')
    if current.get('shapes') != ann.get('shapes'):
        main._write_annotations(project_id, ann)
