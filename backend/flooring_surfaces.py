"""Publish explicit flooring wall features through the same ruler as the canvas."""
from fastapi import HTTPException


def prepare(project_id, ann):
    import main
    from agent_runtime import candidates
    conditions = {row['id']: row for row in ann.get('conditions', [])}
    grouped, records = {}, {}
    for shape in ann.get('shapes', []):
        condition = conditions.get(shape.get('condition_id')) or {}
        wall = shape.get('wall') or {}
        if (shape.get('measure_role') != 'surface_area' or condition.get('drywall')
                or not any(wall.get(key) for key in ('openings', 'niches', 'benches', 'curbs', 'ponies', 'seg_heights'))):
            continue
        if str(condition.get('flooring_type', '')).lower() not in ('ceramic', 'porcelain', 'stone') and condition.get('labor_class') not in ('wall', 'wall_tile', 'thin_brick'):
            continue
        dependency = candidates.snapshot(project_id, shape['sheet_id'], ann)
        grouped.setdefault(condition['id'], []).append({'shape': shape, 'dependencies': dependency})
    for cid, items in grouped.items():
        values = main._candidate_metrics(items, conditions[cid])
        if len(values) != len(items):
            raise HTTPException(503, 'Incomplete wall feature measurement; no estimate was changed')
        for item, value in zip(items, values):
            if candidates.snapshot(project_id, item['shape']['sheet_id'], ann) != item['dependencies']:
                raise HTTPException(409, 'Wall source or calibration changed; review the wall before publication')
            item['shape']['computed'] = value
            records[item['shape']['id']] = item['dependencies']
    return records
