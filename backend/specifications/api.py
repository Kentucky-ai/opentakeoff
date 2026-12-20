"""Authenticated, trade-neutral local evidence operations; no implicit AI calls."""
from fastapi import APIRouter,Depends,HTTPException,Query
from pydantic import BaseModel,ConfigDict,Field

from deps import current_user,is_read_only
from project_access import can_access
from . import service,storage
from . import review
from . import quotes
from . import instructions
from . import roles
from . import requirements
from fastapi.responses import Response

router=APIRouter(prefix='/api/projects/{project_id}/specifications',tags=['specifications'])


def authorized(project_id:str,user=Depends(current_user)):
    storage.root(project_id)
    if not can_access(project_id,user,'read'):raise HTTPException(403,'project access required')
    return user


class IndexRequest(BaseModel):
    model_config=ConfigDict(extra='forbid')
    source_sha256:str=Field(pattern=r'^[a-f0-9]{64}$')


@router.get('')
def inventory(project_id:str,offset:int=Query(0,ge=0),limit:int=Query(20,ge=1,le=40),user=Depends(authorized)):
    return service.inventory(project_id,offset=offset,limit=limit)


@router.post('/index')
def start_index(project_id:str,body:IndexRequest,user=Depends(authorized)):
    if is_read_only(user) or not can_access(project_id,user,'edit'):raise HTTPException(403,'project editing permission required to start indexing')
    storage.source(project_id,body.source_sha256)
    from . import intake
    row=intake.request(project_id,body.source_sha256,retry=True)
    return {'state':row['state'],'source_sha256':body.source_sha256,'paid_model_work':False}


@router.post('/source-role')
def classify_source(project_id:str,body:roles.RoleRequest,user=Depends(authorized)):
    result=roles.update(project_id,body,user)
    if body.role=='specification':
        from . import intake
        intake.request(project_id,body.source_sha256)
    return result


@router.get('/requirements')
def requirement_inventory(project_id:str,offset:int=Query(0,ge=0),limit:int=Query(20,ge=1,le=40),
                          budget:int=Query(8000,ge=1024,le=12000),user=Depends(authorized)):
    return requirements.inventory(project_id,offset=offset,limit=limit,budget=budget)


@router.post('/requirements')
def propose_requirement(project_id:str,body:requirements.ProposeRequest,user=Depends(authorized)):
    return requirements.propose(project_id,body,user)


class LegacyInputRequest(BaseModel):
    model_config=ConfigDict(extra='forbid')
    requirement_ids:list[str]=Field(min_length=1,max_length=12)


@router.post('/requirements/legacy-input')
def requirement_legacy_input(project_id:str,body:LegacyInputRequest,user=Depends(authorized)):
    return requirements.legacy_input(project_id,body.requirement_ids)


@router.get('/requirements/{identifier}')
def requirement_detail(project_id:str,identifier:str,user=Depends(authorized)):
    return requirements.detail(project_id,identifier)


@router.get('/requirements/{identifier}/context')
def requirement_context(project_id:str,identifier:str,user=Depends(authorized)):
    return requirements.context(project_id,identifier)


@router.post('/requirements/{identifier}/review')
def review_requirement(project_id:str,identifier:str,body:requirements.ReviewRequest,user=Depends(authorized)):
    return requirements.review(project_id,identifier,body,user)


@router.get('/search')
def search(project_id:str,source_sha256:str=Query(pattern=r'^[a-f0-9]{64}$'),q:str=Query(min_length=1,max_length=1000),
           budget:int=Query(8000,ge=1024,le=12000),offset:int=Query(0,ge=0,le=100),limit:int=Query(10,ge=1,le=20),
           section_id:str|None=Query(None,pattern=r'^(section-[a-f0-9]{64}|unclassified)$'),
           trade:str|None=Query(None,min_length=1,max_length=60),user=Depends(authorized)):
    return service.search(project_id,source_sha256,q,budget=budget,offset=offset,limit=limit,section_id=section_id,trade=trade)


@router.get('/trades')
def trades(project_id:str,user=Depends(authorized)):
    return service.trade_overview(project_id)


@router.get('/trade')
def trade_packet(project_id:str,trade:str=Query(min_length=1,max_length=60),topic:str|None=Query(None,max_length=30),
                 budget:int=Query(8000,ge=1024,le=12000),offset:int=Query(0,ge=0),user=Depends(authorized)):
    return service.trade_packet(project_id,trade,topic=topic,budget=budget,offset=offset)


@router.get('/article')
def article(project_id:str,source_sha256:str=Query(pattern=r'^[a-f0-9]{64}$'),
            section_id:str=Query(pattern=r'^section-[a-f0-9]{64}$'),article:str=Query(pattern=r'^\d{1,2}\.\d{1,2}$'),
            budget:int=Query(8000,ge=1024,le=12000),offset:int=Query(0,ge=0),user=Depends(authorized)):
    return service.read_article(project_id,source_sha256,section_id,article,budget=budget,offset=offset)


@router.get('/sections')
def sections(project_id:str,source_sha256:str=Query(pattern=r'^[a-f0-9]{64}$'),
             offset:int=Query(0,ge=0),limit:int=Query(40,ge=1,le=80),
             q:str=Query('',max_length=200),user=Depends(authorized)):
    return service.outline(project_id,source_sha256,offset=offset,limit=limit,q=q)


@router.get('/status')
def status(project_id:str,user=Depends(authorized)):
    return service.status(project_id)


@router.get('/clause')
def clause(project_id:str,source_sha256:str=Query(pattern=r'^[a-f0-9]{64}$'),
           clause_id:str=Query(pattern=r'^clause-[a-f0-9]{64}$'),
           budget:int=Query(8000,ge=1024,le=12000),offset:int=Query(0,ge=0),
           table_cell_offset:int|None=Query(None,ge=0),user=Depends(authorized)):
    return service.read_clause(project_id,source_sha256,clause_id,budget=budget,offset=offset,table_cell_offset=table_cell_offset)


@router.get('/section')
def section(project_id:str,source_sha256:str=Query(pattern=r'^[a-f0-9]{64}$'),
            section_id:str=Query(pattern=r'^(section-[a-f0-9]{64}|unclassified)$'),
            budget:int=Query(8000,ge=1024,le=12000),offset:int=Query(0,ge=0),
            limit:int=Query(20,ge=1,le=40),user=Depends(authorized)):
    return service.read_section(project_id,source_sha256,section_id,budget=budget,offset=offset,limit=limit)


@router.get('/coverage')
def coverage(project_id:str,source_sha256:str=Query(pattern=r'^[a-f0-9]{64}$'),
             offset:int=Query(0,ge=0),limit:int=Query(40,ge=1,le=80),user=Depends(authorized)):
    return service.coverage(project_id,source_sha256,offset=offset,limit=limit)


@router.get('/review')
def review_inventory(project_id:str,source_sha256:str=Query(pattern=r'^[a-f0-9]{64}$'),
                     work_package_id:str=Query(pattern=r'^[a-zA-Z0-9][a-zA-Z0-9_-]{0,79}$'),
                     offset:int=Query(0,ge=0),limit:int=Query(40,ge=1,le=80),
                     state:review.State|None=None,user=Depends(authorized)):
    return review.inventory(project_id,source_sha256,work_package_id,offset=offset,limit=limit,state=state)


@router.post('/review')
def review_clauses(project_id:str,body:review.ReviewRequest,user=Depends(authorized)):
    return review.update(project_id,body,user)


@router.get('/quote')
def exact_quote(project_id:str,source_sha256:str=Query(pattern=r'^[a-f0-9]{64}$'),
                generation_id:str=Query(pattern=r'^generation-[a-f0-9]{64}$'),
                clause_id:str=Query(pattern=r'^clause-[a-f0-9]{64}$'),quote:str=Query(min_length=1,max_length=4000),
                start_offset:int|None=Query(None,ge=0),budget:int=Query(12000,ge=1024,le=12000),user=Depends(authorized)):
    return quotes.read(project_id,source_sha256,generation_id,clause_id,quote,start_offset=start_offset,budget=budget)


@router.get('/source')
def original_source(project_id:str,source_sha256:str=Query(pattern=r'^[a-f0-9]{64}$'),user=Depends(authorized)):
    row,path=storage.source(project_id,source_sha256)
    # Snapshot verified bytes before returning: a renamed upload path must not
    # change between integrity checking and a later FileResponse file open.
    from hashlib import sha256
    try:
        with path.open('rb') as stream:data=stream.read(256*1024*1024+1)
    except OSError:raise HTTPException(409,'source bytes are unavailable') from None
    if len(data)>256*1024*1024:raise HTTPException(413,'source exceeds supported byte envelope')
    if sha256(data).hexdigest()!=source_sha256:raise HTTPException(409,'source bytes changed during download')
    return Response(data,media_type='application/pdf',headers={'Cache-Control':'private, no-store',
        'Content-Disposition':'inline','X-Content-Type-Options':'nosniff'})


@router.get('/instructions/preview')
def instruction_preview(project_id:str,conversation_id:str=Query(pattern=r'^c_[a-f0-9]{16}$'),
                        turn_id:str=Query(pattern=r'^[A-Za-z0-9_-]{1,40}$'),user=Depends(authorized)):
    return instructions.preview(project_id,user,conversation_id,turn_id)[0]


@router.get('/instructions')
def instruction_inventory(project_id:str,offset:int=Query(0,ge=0),limit:int=Query(20,ge=1,le=40),
                          budget:int=Query(8000,ge=1024,le=12000),user=Depends(authorized)):
    return instructions.inventory(project_id,offset=offset,limit=limit,budget=budget)


@router.post('/instructions')
def confirm_instruction(project_id:str,body:instructions.ConfirmRequest,user=Depends(authorized)):
    return instructions.confirm(project_id,user,body)


@router.get('/instructions/{identifier}')
def instruction_detail(project_id:str,identifier:str,user=Depends(authorized)):
    return instructions.view(project_id,instructions.load(project_id,identifier),include_evidence=True)


@router.get('/instructions/{identifier}/context')
def instruction_context(project_id:str,identifier:str,user=Depends(authorized)):
    return instructions.read_context(project_id,identifier,user)


@router.post('/instructions/{identifier}/revoke')
def revoke_instruction(project_id:str,identifier:str,body:instructions.RevokeRequest,user=Depends(authorized)):
    return instructions.revoke(project_id,identifier,user,body)
