"""Private read-only geometry worker. Uses existing engines; has no auth or writes."""
from pathlib import Path

from fastapi import HTTPException


def run(request):
    import sheet_image
    source=Path(request['source_dir'])
    if request['operation']=='trace_room':
        import main
        if request.get('sam_models'):
            import os
            os.environ['SPLINE_SAM_MODELS']=request['sam_models']
        body=main.AgentTraceRoomBody.model_validate(request['body'])
        return main._trace_room_geometry(source,body,request['annotations'],request['upp'],
                                        request['page_pt'],main._node_bin())
    if request['operation']!='conversation':raise ValueError('unsupported geometry operation')
    def fetch(crop,drop,sheet=None):
        try:
            return sheet_image.extract_sheet_vectors(source,sheet or request['sheet_key'],
                crop=tuple(crop),drop_layers=set(drop or ()),
                include_luminance=request.get('job',{}).get('include_luminance',
                    request.get('job',{}).get('wire',{}).get('engine')=='v2'))
        except (FileNotFoundError,IndexError):
            return {'segs':[],'flags':[],'page_pt':None,'truncated':False}
    from geometry_conversation import converse,node_bin
    return converse(node_bin(),request['mode'],request['job'],fetch,
                    timeout_s=request['timeout']+2)


if __name__=='__main__':
    from specifications import worker
    original=run
    def safe(request):
        try:return original(request)
        except HTTPException as error:return {'error':{'status_code':error.status_code,'detail':error.detail}}
    worker.run=safe
    worker.main()
