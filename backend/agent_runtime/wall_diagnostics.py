"""Advisory wall-face relationships and existing source-door evidence; no automatic deduction."""
import math
from shapely.geometry import LineString,Polygon,box
from shapely.ops import unary_union
from agent_runtime.geometry_diagnostics import source_wall_strips


def parallel_parts(a,b,max_gap):
    """Project open segments, without closing runs or inventing a centerline."""
    for p,q in zip(a.coords,list(a.coords)[1:]):
        ux,uy=q[0]-p[0],q[1]-p[1];length=math.hypot(ux,uy)
        if not length:continue
        ux,uy=ux/length,uy/length
        for r,s in zip(b.coords,list(b.coords)[1:]):
            vx,vy=s[0]-r[0],s[1]-r[1];other=math.hypot(vx,vy)
            if not other or abs(ux*vy-uy*vx)/other>math.sin(math.radians(2)):continue
            t0=(r[0]-p[0])*ux+(r[1]-p[1])*uy
            t1=(s[0]-p[0])*ux+(s[1]-p[1])*uy
            lo,hi=max(0,min(t0,t1)),min(length,max(t0,t1))
            if hi-lo<1:continue
            aa=[(p[0]+ux*t,p[1]+uy*t) for t in (lo,hi)]
            bb=[(r[0]+vx*(t-t0)/(t1-t0),r[1]+vy*(t-t0)/(t1-t0)) for t in (lo,hi)]
            offsets=[(v[0]-u[0])*(-uy)+(v[1]-u[1])*ux for u,v in zip(aa,bb)]
            gaps=list(map(abs,offsets))
            if min(gaps)<=1e-9 or max(gaps)>max_gap or offsets[0]*offsets[1]<=0:continue
            band=Polygon([aa[0],aa[1],bb[1],bb[0]])
            yield unary_union([LineString(aa),LineString(bb)]),band,hi-lo,min(gaps),max(gaps)


def source_context(project_id,dep,lines,fx,fy,openings):
    region=box(*unary_union(lines).bounds).buffer(5)
    walls,status=source_wall_strips(project_id,dep,region,fx,fy)
    result={'wall_strips':status,'opening_check':{'status':'not_requested'},'opening_proximity_ft':5,
            'parallel_angle_tolerance_degrees':2,'minimum_parallel_length_ft':1}
    doors=[]
    if not openings:return walls,doors,result
    fpp=fx/(dep['dims']['w']/2)
    if not math.isclose(fpp,fy/(dep['dims']['h']/2),rel_tol=1e-12):
        result['opening_check']={'status':'unsupported_anisotropic_door_model'}
        return walls,doors,result
    import sheet_image,store
    from bounded_analysis import run
    ink=sheet_image.extract_sheet_ink(store.PROJECTS_DIR/project_id/'source',dep['sheet_id'])
    if len(ink.get('flags') or [])>100000:
        result['opening_check']={'status':'source_segment_budget'}
        return walls,doors,result
    segs,flags,paths=[],[],[]
    for path in ink.get('subpaths') or []:
        if not region.intersects(box(path['x0']*fx,path['y0']*fy,path['x1']*fx,path['y1']*fy)):continue
        start,end=path['i0'],path['i1']
        if len(flags)+end-start>10000:
            result['opening_check']={'status':'local_segment_budget'}
            return walls,doors,result
        paths.append({**path,'i0':len(flags),'i1':len(flags)+end-start})
        segs.extend(ink['segs'][start*4:end*4]);flags.extend(ink['flags'][start:end])
    local={'segs':segs,'flags':flags,'subpaths':paths,'page_pt':ink['page_pt']}
    response=run({'tool':'trace_line','ink':local,'fpp':fpp,'walls_wkt':walls.wkt if walls is not None else 'GEOMETRYCOLLECTION EMPTY'},
        timeout=2.5,memory_mb=384,module='agent_runtime.wall_diagnostics')
    if response.get('partial'):
        result['opening_check']={'status':response.get('reason','unavailable')}
    else:
        doors=response.get('doors',[])
        result['opening_check']={'status':'checked','source_candidates':len(doors),'local_segments':len(flags),
            'swing_angle_range_degrees':[30,110], 'rejected_source_candidates':response.get('skipped',{}),
            'note':'Swing geometry and neighboring source wall strokes/fills are heuristic opening evidence; no deduction is authorized.'}
    return walls,doors,result


def opening_worker(request):
    from shapely import affinity,from_wkt
    from shapely.prepared import prep
    from wall_fills import door_seals,stroke_index
    ink,fpp=request['ink'],request['fpp']
    walls=affinity.scale(from_wkt(request['walls_wkt']),1/fpp,1/fpp,origin=(0,0))
    tree,lines=stroke_index(ink,fpp)
    # Diagnostic candidates also include the common 45-degree open-door symbol.
    # Existing room-sealing callers retain their narrower default sweep range.
    doors,skipped=door_seals(ink,fpp,prep(walls),tree,lines,sweep_degrees=(30,110))
    if len(doors)>200:return {'partial':True,'reason':'source_door_budget'}
    return {'doors':[{'width_ft':d['width_ft'],'axis_ft':[[v*fpp for v in p] for p in [d['hinge'],d['strike']]]} for d in doors], 'skipped':skipped}


if __name__=='__main__':
    from specifications import worker
    worker.run=opening_worker
    worker.main()
