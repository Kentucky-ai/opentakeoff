"""Refresh managed boundary relations under the existing project commit lock."""
import json
import subprocess

from fastapi import HTTPException


def prepare(project_id, ann):
    import main
    from agent_runtime import candidates
    linked = [s for s in ann.get('shapes', []) if (s.get('origin') or {}).get('method') == 'derive_transitions_v1'
              and ((s.get('origin') or {}).get('derived') or {}).get('link_version') == 1
              and not ((s.get('origin') or {}).get('derived') or {}).get('detached')]
    if not linked:
        return None
    if len(ann.get('shapes', [])) > 10000:
        raise HTTPException(422, 'Split this takeoff before refreshing more than 10000 linked source shapes')
    dependencies = {key: candidates.snapshot(project_id, key, ann) for key in {s['sheet_id'] for s in linked}}
    sheets = {s['sheet_id']: s for s in ann.get('sheets', [])}
    geo = {key: {**sheets[key], **dep['dims'], 'upp': dep['upp']} for key, dep in dependencies.items()}
    try:
        proc = subprocess.run([main._node_bin(), str(main._ENGINE_CLI), 'linked-transitions'],
            input=json.dumps({'shapes': ann['shapes'], 'conditions': ann['conditions'], 'sheetGeo': geo}, allow_nan=False),
            text=True, capture_output=True, timeout=8)
        changes = json.loads(proc.stdout)
        if proc.returncode or not changes.get('ok'):
            raise ValueError('Incomplete linked quantities')
    except (OSError, TypeError, ValueError, subprocess.TimeoutExpired) as error:
        raise HTTPException(503, 'Linked transitions could not be refreshed; no estimate was changed') from error
    if not changes['upserts'] and not changes['removeIds']:
        return None
    record = {'revision': ann.get('rev'), 'dependencies': dependencies, 'changes': changes}
    apply_changes(ann, changes)
    return record


def apply_changes(ann, changes):
    rows = {row['id']: row for row in changes['upserts']}
    before = {row['id'] for row in ann['shapes']}
    removed = set(changes['removeIds'])
    ann['shapes'] = [rows.get(row['id'], row) for row in ann['shapes'] if row['id'] not in removed]
    ann['shapes'].extend(row for key, row in rows.items() if key not in before)
