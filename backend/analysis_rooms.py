"""Private geometry worker; no keys, HTTP requests or project writes."""
import json
from pathlib import Path
from types import SimpleNamespace
from fastapi import HTTPException


def run(request):
    import sheet_image
    body=SimpleNamespace(**request['body'])
    source_dir=Path(request['source_dir']);ann=request['annotations']
    doc=sheet_image.extract_sheet_text(source_dir,body.sheet_id)
    lines=doc.get('lines') or [];page_pt=doc['page_pt'];upp=request['upp']
    def checkpoint(rooms,examined,total):
        path=Path(request['partial_path']);temporary=path.with_suffix('.tmp')
        temporary.write_text(json.dumps({'rooms':rooms,'coverage':{
            'analyzed_fraction':examined/total if total else 0,'labels_examined':examined,'labels_total':total}}))
        temporary.replace(path)
    if body.engine=='flood':
        from geometry_conversation import converse,node_bin
        def fetch(crop,drop):
            return sheet_image.extract_sheet_vectors(source_dir,body.sheet_id,crop=tuple(crop),drop_layers=set(drop or ()))
        def partial(value):
            path=Path(request['partial_path']);temporary=path.with_suffix('.tmp')
            temporary.write_text(json.dumps({'sheet':body.sheet_id,'calibrated':bool(upp),**value}))
            temporary.replace(path)
        named_rooms=[]
        try:   # room names and their boxes as the Plan Indexer read them (graph.rooms[].name_bbox, page fractions)
            import plan_index
            graph=plan_index.graph(source_dir.parent) or {}
            graph=graph.get('graph',graph)
            named_rooms=[{'tag':r['tag'],'bbox':r['bbox'],'name_bbox':r['name_bbox']} for r in graph.get('rooms') or []
                         if r.get('sheet')==body.sheet_id and r.get('name') and r.get('tag')
                         and len(r.get('bbox') or [])==4 and len(r.get('name_bbox') or [])==4]
        except Exception:   # noqa: BLE001 - no indexed read: shape-validated labels only, as before the index
            named_rooms=[]
        result=converse(node_bin(),'detect-rooms',
            {'page_pt':page_pt,'lines':lines,'named_rooms':named_rooms,'units_per_px':upp,'min_area_sf':body.min_area_sf,
             'sensitivity':body.sensitivity,'rooms':body.rooms,'max_rooms':body.max_rooms,'region':body.region},fetch,timeout_s=44,partial_cb=partial)
        return {'sheet':body.sheet_id,'calibrated':bool(upp),**result}
    from main import _sheet_fill_aids,_fill_sheet,_wall_trace
    # The wall tracers run in Python, so this drive does not need node at
    # all: label seeds (the plan says where the rooms are), the ladder, the
    # tracer, and a dedupe against what the estimator has already accepted.
    import detect_cells
    if not upp:
        raise HTTPException(status_code=422, detail=(
            f"the {body.engine} engine needs the sheet scale (set_scale first) — "
            "wall classification is in FEET"))
    W, H = page_pt
    ft_per_pt = 2.0 * upp
    page_ft = (W * ft_per_pt, H * ft_per_pt)

    if body.engine == "fills":
        saved_splits, saved_excludes = _sheet_fill_aids(ann, body.sheet_id)
        fill_sheet = _fill_sheet(source_dir, body.sheet_id, ft_per_pt,
                                 body.splits if body.splits is not None else saved_splits,
                                 body.excludes if body.excludes is not None else saved_excludes)

        def _trace(seed):
            return fill_sheet.trace(seed)
    else:
        def _trace(seed):
            return _wall_trace(source_dir, body.sheet_id, seed, ft_per_pt, page_ft, body.engine)

    # Which DRAWING on this sheet. A page is often an equipment plan above a
    # finish plan, both carrying room numbers, and seeding both puts rooms
    # on the wrong one. Their own committed ink says where they are working.
    region = tuple(body.region) if body.region and len(body.region) == 4 else None
    region_from = "stated" if region else ""
    if region is None and not body.whole_sheet:
        region = detect_cells.committed_region(ann.get("shapes") or [], body.sheet_id)
        region_from = "your committed shapes on this sheet" if region else ""
    rooms, report = detect_cells.drive(
        lines=lines, shapes=ann.get("shapes") or [], sheet_id=body.sheet_id,
        trace=_trace, page_ft=page_ft, upp=upp, wanted=body.rooms,
        engine=body.engine, max_rooms=body.max_rooms,
        min_area_sf=body.min_area_sf or detect_cells.MIN_AREA_SF,
        skip_taken=body.skip_taken, region=region,on_progress=checkpoint)
    if region_from:
        report["region_from"] = region_from
    res = {"label_count": report["labels"]}
    out = {"sheet": body.sheet_id, "calibrated": bool(upp), "rooms": rooms,
           "engine": body.engine, "page_pt": page_pt, "units_per_px": upp,
           **report}
    out['coverage']={'analyzed_fraction':1 if not report.get('remaining') else
        (report['labels']-len(report['remaining']))/max(1,report['labels']),
        'labels_total':report['labels']}
    out['partial']=bool(report.get('remaining') or report.get('no_clean_ring'))
    if out['partial']:out['reason']='no_closed_boundary' if report.get('no_clean_ring') else 'region_too_large'
    return out


if __name__=='__main__':
    from specifications import worker
    original=run
    def safe(request):
        try:return original(request)
        except HTTPException as error:return {'error':{'status_code':error.status_code,'detail':error.detail}}
    worker.run=safe
    worker.main()
