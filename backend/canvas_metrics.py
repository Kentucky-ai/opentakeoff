"""Recompute saved quantities from source geometry using the canvas's shared ruler."""
import json
import logging
import math
import subprocess
from fastapi import HTTPException

log=logging.getLogger('spline.canvas')


def recompute(project_id,annotations):
    import main
    from agent_runtime.candidates import snapshot,_geometry
    from agent_runtime.calibration import require_supported
    conditions=annotations.get('conditions') or []
    inputs=[];shapes=[];dependencies={}
    for shape in annotations.get('shapes') or []:
        # Historic quantity-only records are not drawn geometry. Keep their
        # entered quantities explicitly unverified; never invent vertices.
        if 'verts_norm' not in shape:
            shape['quantity_status']={'state':'unverified','reason':'quantity_only_record_without_source_geometry'}
            continue
        old=shape.pop('computed',None)
        shape.pop('quantity_status',None)
        role=shape.get('measure_role') or 'floor_area'
        if role=='count':
            shape['computed']={'count':1}
            continue
        try:
            _geometry(shape.get('verts_norm'),'linear' if role=='surface_area' else 'floor_area' if role=='deduct' else role)
            sheet=shape.get('sheet_id')
            if sheet not in dependencies:
                # a sheet's answer (good or a refusal) is the same for every shape on it: ask once. A missing or
                # superseded source used to be asked again per shape (20,000 shapes = 20,000 disk reads per save)
                try:dependencies[sheet]=snapshot(project_id,sheet,annotations)
                except HTTPException as refusal:dependencies[sheet]=refusal
            dependency=dependencies[sheet]
            if isinstance(dependency,HTTPException):raise dependency
            require_supported(dependency,role,shape=shape)
            if not dependency.get('upp') and dependency['calibration']['support'] not in ('contained_regions','orthogonal_axes'):
                raise HTTPException(422,'Calibrate this sheet before computing quantities.')
            inputs.append({'shape':shape,'dependencies':dependency});shapes.append((shape,old))
        except HTTPException as error:
            shape['quantity_status']={'state':'unavailable','reason':str(error.detail)}
    if not inputs:return
    node=main._node_bin()
    if not node:raise HTTPException(503,'Saving measured geometry requires the shared quantity ruler.')
    result=None
    try:
        result=subprocess.run([node,str(main._ENGINE_CLI),'quantity-preview'],
            input=json.dumps({'items':inputs,'conditions':conditions},allow_nan=False),
            capture_output=True,text=True,timeout=8+len(inputs)/1000)   # a big takeoff gets time in proportion, never a save refused for size
        reply=json.loads(result.stdout)
        values=reply['quantities']
        if result.returncode or not reply.get('ok') or len(values)!=len(inputs):raise ValueError('incomplete metrics')
        from agent_runtime.validation import _validate
        _validate({'type':'array','items':{'type':'object'}},values,'saved quantities')
    except (OSError,ValueError,KeyError,subprocess.TimeoutExpired) as error:
        # the cause, never the document: the engine's exit and the last line it wrote (no labels, coordinates or prices)
        err=(getattr(result,'stderr','') or '').strip().splitlines()
        why=next((line for line in reversed(err) if 'Error' in line),err[-1] if err else '')
        log.warning('quantity ruler failed: %s (exit %s) %s',type(error).__name__,getattr(result,'returncode',None),why[:300])
        if any('ERR_MODULE_NOT_FOUND' in line for line in err):
            # a checkout without its JavaScript packages (frontend/node_modules): say so, not "did not complete"
            raise HTTPException(503,'The shared quantity ruler is not installed (run npm ci in frontend/); '
                                    'the document was not saved.') from error
        raise HTTPException(503,'Quantity calculation did not complete; the document was not saved.') from error
    for (shape,old),value in zip(shapes,values):
        if old is not None and old!=value:
            # No customer labels, coordinates or prices in the mismatch log.
            log.warning('Client quantity hints disagreed with the shared ruler (role=%s)',shape.get('measure_role','floor_area'))
        shape['computed']=value
