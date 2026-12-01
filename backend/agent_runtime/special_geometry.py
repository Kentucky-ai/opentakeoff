"""Validation for existing saved curve/stair methods; no second measurement engine."""
import math
from fastapi import HTTPException
from shapely.geometry import Polygon


def validate(shape, role, dependencies):
    if 'curved' in shape and not isinstance(shape['curved'],bool):
        raise HTTPException(422,'Curve flag must be a boolean')
    if shape.get('curved'):
        if role!='linear' or shape.get('stair') or shape.get('verts_norm_holes') or len(shape['verts_norm'])>256:
            raise HTTPException(422,'Saved spline verification requires one linear path with at most 256 control points')
        return {'id':'canvas.catmull_rom_linear','version':'1','basis':'saved_control_points',
                'note':'Uses the same bounded spline approximation as the canvas; source-curve identity and construction scope are not graded.'}
    if 'stair' not in shape:
        return None
    st=shape['stair']
    if role!='floor_area' or not isinstance(st,dict) or st.get('kind') not in ('flight','landing') or shape.get('verts_norm_holes'):
        raise HTTPException(422,'Saved stair verification requires a flight or landing rectangle without cutouts')
    if st.get('run_axis','auto') not in ('auto','long','short'):
        raise HTTPException(422,'Unsupported stair run axis')
    for key in ('skirts','hollywood','wrap_risers','top_nosing','nosing'):
        if key in st and not isinstance(st[key],bool):
            raise HTTPException(422,'Stair options must be booleans')
    if 'sides' in st and (not isinstance(st['sides'],list) or len(st['sides'])!=2 or any(s not in ('wall','open') for s in st['sides'])):
        raise HTTPException(422,'Stair sides require two explicit wall/open values')
    if st['kind']=='flight':
        for key in ('treads','risers','tread_in','riser_in'):
            v=st.get(key)
            if isinstance(v,bool) or not isinstance(v,(int,float)) or not math.isfinite(v) or not 0<v<=1000:
                raise HTTPException(422,'Flight verification needs explicit positive tread/riser counts and dimensions in inches')
            if key in ('treads','risers') and (int(v)!=v or v>500):
                raise HTTPException(422,'Stair counts must be whole numbers from 1 to 500')
    dep=dependencies
    pts=[(x*dep['dims']['w'],y*dep['dims']['h']) for x,y in shape['verts_norm']]
    polygon=Polygon(pts)
    if len(set(pts))!=4 or not polygon.is_valid or polygon.area<=0 or not math.isclose(
            polygon.area,polygon.minimum_rotated_rectangle.area,rel_tol=1e-4,abs_tol=1e-6):
        raise HTTPException(422,'Stair measurement requires a nonzero rectangular flight or landing')
    return {'id':'canvas.authored_stair','version':'1','basis':'saved_rectangle_and_authored_inputs',
            'note':'Counts and heights are saved inputs; source note interpretation and construction scope are not graded.'}


def compare(stored,current,prefix=''):
    """Compare all saved fields that the current ruler emits, including stair quantities."""
    paths=[];mismatch=False
    if not isinstance(stored,dict):
        return [],bool(stored)
    for key,value in current.items():
        if key not in stored:continue
        path=f'{prefix}.{key}' if prefix else key
        old=stored[key]
        if isinstance(value,dict):
            sub,bad=compare(old,value,path);paths.extend(sub);mismatch |= bad
        else:
            paths.append(path)
            if isinstance(value,(int,float)) and not isinstance(value,bool):
                mismatch |= isinstance(old,bool) or not isinstance(old,(int,float)) or not math.isfinite(old) or not math.isclose(old,value,abs_tol=.005,rel_tol=1e-9)
            else:mismatch |= old!=value
    return paths,mismatch
