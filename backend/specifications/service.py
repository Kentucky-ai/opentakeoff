"""One project evidence service for HTTP, the browser and agent tools."""
from __future__ import annotations

import re

from fastapi import HTTPException

import background_jobs
from . import storage
from .retrieval import evidence, candidates, exact_identifiers


def _metadata_page(reply, field, rows, *, offset, total):
    """Page complete source metadata records within the chat result byte bound.

    Never sample warnings or section/source identities. A row that cannot fit
    alone is an explicit error rather than a successful empty continuation.
    """
    from .reads import serialized_size
    reply = {**reply, field: [], 'offset': offset, 'next_offset': None,
             'omitted_due_to_budget': False}
    for row in rows:
        reply[field].append(row)
        end = offset + len(reply[field])
        reply['next_offset'] = end if end < total else None
        if serialized_size(reply) > 12000:
            reply[field].pop()
            reply['omitted_due_to_budget'] = True
            break
    end = offset + len(reply[field])
    reply['next_offset'] = end if end < total else None
    if not reply[field] and rows:
        raise HTTPException(422, 'One specification metadata record exceeds the 12000-byte evidence bound; its contents were not supplied.')
    if serialized_size(reply) > 12000:
        raise HTTPException(422, 'Specification metadata exceeds the 12000-byte evidence bound; its contents were not supplied.')
    return reply


def index(project_id,source_sha256):
    """A spec book is read by the Plan Indexer (kind=specs), a paid Kentucky AI feature: the source is sent once and
    its evidence generation is published here. Without the Plan Indexer the intake says so (state "locked")."""
    row,_=storage.source(project_id,source_sha256)
    import kentucky_ai
    import plan_indexer_client
    from . import intake
    intake.progress(project_id,source_sha256,state='running',stage='plan_indexer',message='Sent to the Plan Indexer')
    result=plan_indexer_client.index_specs(project_id,storage.root(project_id).parent,[row])
    if result['state']=='locked':
        intake.progress(project_id,source_sha256,state='locked',stage='plan_indexer',message=result['message'])
        return {'state':'locked','feature':'plan_indexer','message':result['message']}
    if result['state']=='error' and result.get('code') in kentucky_ai.MONEY_REFUSALS:
        # the company's monthly spending limit (or its card) stopped the job: the platform's own words, whole, and no
        # exception class in front of them (e2e 2026-11-25: "Indexing stopped · RuntimeError: This would go over ...")
        intake.progress(project_id,source_sha256,state='error',stage='plan_indexer',message=result['message'])
        return {'state':'error','code':result['code'],'message':result['message']}
    if result['state']=='error':
        raise RuntimeError(result['message'] or 'The Plan Indexer could not read this specification')
    generation=storage.load(project_id,source_sha256)
    if generation is None:
        intake.progress(project_id,source_sha256,state='running',stage='plan_indexer',
                        message='The Plan Indexer is still reading this specification')
        return {'state':'running'}
    return {'generation_id':generation.id,'coverage':generation.coverage_summary(),'semantic':{'state':'not_configured'}}


def inventory(project_id,*,offset=0,limit=20):
    from .roles import describe
    sources=storage.source_entries(project_id)
    pointers=storage.active(project_id)
    rows=[]
    for source in sources[offset:offset+limit]:
        from . import intake
        state=pointers.get(source['sha256'])
        progress=intake.state(project_id,source['sha256'])
        # Inventory is context, not an exhaustive page/status endpoint. Avoid
        # repeating hundreds of page numbers and the coverage packet in every
        # model read; detailed source coverage remains separately pageable.
        progress_summary={k:progress[k] for k in ('state','message','request_id','requested_at','job_id','stage',
            'status','route_counts','ocr_required_pages','native_pages','ocr_pages','fallback_pages','fallback_reasons') if k in progress}
        if isinstance(progress.get('pages'),list):progress_summary['pages_in_stage']=len(progress['pages'])
        rows.append({'source_sha256':source['sha256'],'name':source['name'],
            **describe(source),
            'intake':progress_summary,
            'revises':source.get('revises'),'revision':source.get('rev',1),
            'indexed':bool(state),'generation_id':state.get('generation_id') if state else None,
            'semantic':state.get('semantic',{'state':'not_indexed'}) if state else {'state':'not_indexed'},
            'coverage':state.get('coverage') if state else None})
    return _metadata_page({'schema':'opentakeoff.spec_index.v1','total':len(sources),
            'interpretation_complete':False},'sources',rows,offset=offset,total=len(sources))


def require_generation(project_id,sha):
    generation=storage.load(project_id,sha)
    if generation is None:raise HTTPException(409,'This source has no specification index yet. Local indexing is separate from paid analysis.')
    return generation




def search(project_id,sha,query,*,budget=8000,offset=0,limit=10,section_id=None,model_order=True):
    generation=require_generation(project_id,sha)
    try:
        lexical=candidates(generation,storage.lexical_path(project_id,generation),query,section_id=section_id)
        protected=exact_identifiers(generation,query)
        scope_ids={c.id for c in generation.clauses if section_id is None or
                   c.section_id==(None if section_id=='unclassified' else section_id)}
        protected=[identifier for identifier in protected if identifier in scope_ids]
        ranked=lexical;mode='lexical';diagnostics={'semantic':'not_configured','reranker':'not_configured'}
        # Local search over the published evidence is lexical; the semantic and model-ordered lanes were part of
        # the specification reader, now the Plan Indexer.
        ranked=list(dict.fromkeys(protected+ranked))[:80]
        diagnostics['exact_protected_candidates']=len(protected)
        return evidence(generation,storage.lexical_path(project_id,generation),query,budget=budget,offset=offset,limit=limit,
            ranked_ids=ranked,retrieval_mode=mode,retrieval_diagnostics=diagnostics,section_id=section_id)
    except ValueError as error:raise HTTPException(422,str(error)) from None


def outline(project_id,sha,*,offset=0,limit=40,q=''):
    generation=require_generation(project_id,sha)
    sections=generation.sections
    query=q.strip()
    if query:
        words=re.findall(r'\w+',query.casefold())
        sections=[s for s in sections if words and all(
            word in f'{s.number or ""} {s.title or ""}'.casefold()
            or (word.isdecimal() and word in re.sub(r'[\s-]','',s.number or '')) for word in words)]
    rows=[{'section_id':s.id,'number':s.number,'title':s.title,'boundary_status':s.boundary_status,
           'clause_count':sum(c.section_id==s.id for c in generation.clauses)} for s in sections[offset:offset+limit]]
    return _metadata_page({'schema':'opentakeoff.spec_sections.v1',
            'source_sha256':generation.source_sha256,'generation_id':generation.id,'total':len(sections),
            'unclassified_clause_count':sum(c.section_id is None for c in generation.clauses),
            'unclassified_section_id':'unclassified',
            'interpretation_complete':False,
            **({'query':query,'unfiltered_total':len(generation.sections),'absence_claimed':False} if query else {})},
            'sections',rows,offset=offset,total=len(sections))


def coverage(project_id,sha,*,offset=0,limit=40):
    generation=require_generation(project_id,sha)
    rows=[{'page_ordinal':p.ordinal,'route':p.route,'status':p.status,'quality_flags':p.quality_flags,
           'errors':p.errors,'blocks':len(p.block_ids)} for p in generation.pages[offset:offset+limit]]
    return _metadata_page({'schema':'opentakeoff.spec_coverage.v1',
            'source_sha256':generation.source_sha256,'generation_id':generation.id,
            'summary':generation.coverage_summary(),'total':len(generation.pages)},
            'pages',rows,offset=offset,total=len(generation.pages))


def read_clause(project_id,sha,clause_id,*,budget=8000,offset=0,table_cell_offset=None):
    from .reads import clause_read, table_cells_read
    generation=require_generation(project_id,sha)
    try:
        if table_cell_offset is not None:
            if offset:
                raise ValueError('Read table cells and clause text offsets in separate requests')
            return table_cells_read(generation,clause_id,budget=budget,cell_offset=table_cell_offset)
        return clause_read(generation,clause_id,budget=budget,offset=offset)
    except LookupError:raise HTTPException(404,'source clause not found') from None
    except ValueError as error:raise HTTPException(422,str(error)) from None


def read_section(project_id,sha,section_id,*,budget=8000,offset=0,limit=20):
    from .reads import section_read,serialized_size
    generation=require_generation(project_id,sha)
    number=next((s.number for s in generation.sections if s.id==section_id),None)
    citations=_drawing_citations(project_id,number) if offset==0 and number else None
    # The first page names the drawings that cite this section, by sheet. Their room is reserved before clauses fill
    # the page; a budget too small to spare it keeps every clause and only the count.
    reserve=serialized_size({'drawing_citations':citations})+2 if citations else 0
    if reserve and budget-reserve<1024:reserve=0
    try:reply=section_read(generation,section_id,budget=budget-reserve,offset=offset,limit=limit)
    except LookupError:raise HTTPException(404,'source section not found') from None
    except ValueError as error:raise HTTPException(422,str(error)) from None
    if citations:
        brief={k:v for k,v in citations.items() if k!='sheets'}|{'sheets_omitted':True}
        fitting=next((v for v in (citations,brief) if serialized_size({**reply,'drawing_citations':v})<=budget),None)
        if fitting is not None:reply['drawing_citations']=fitting
        elif serialized_size({**reply,'drawing_citations_omitted':True})<=budget:reply['drawing_citations_omitted']=True
        reply['token_count_upper_bound']=serialized_size(reply)
    return reply


def _drawing_citations(project_id,number):
    """Drawings printing this section number, grouped by sheet: sheet numbers and node IDs, never drawing wording."""
    from .crossref import drawing_citations
    try:found=drawing_citations(project_id,number,limit=40)
    except (HTTPException,OSError,ValueError,KeyError):return {'state':'drawing_index_unavailable','count':0,'absence_claimed':False}
    sheets={}
    for c in found.pop('citations',[]):
        row=sheets.setdefault(c['sheet'],{'sheet':c['sheet'],'sheet_number':c.get('sheet_number'),'count':0,'node_ids':[]})
        row['count']+=1
        if len(row['node_ids'])<3:row['node_ids'].append(c['node_id'])
    return {**found,'sheets':list(sheets.values())[:8],'sheets_has_more':len(sheets)>8 or found.get('has_more',False)}


def status(project_id):
    from collab.config import enabled
    if not enabled():result=background_jobs.status(project_id,kind='_run_spec_index') or {'state':'idle'}
    else:
        from collab.team_gate import team
        shared_status = team("job_queue").status
        result=shared_status(project_id,kind='_run_spec_index')
    from . import intake
    sources=[{'source_sha256':row['sha256'],**{k:v for k,v in intake.state(project_id,row['sha256']).items()
             if k in ('native_pages','ocr_pages','fallback_pages','fallback_reasons','route_counts',
                      'ocr_required_pages','stage','message','state')}} for row in storage.source_entries(project_id)]
    result={**result,'sources':sources}
    for key in ('native_pages','ocr_pages','fallback_pages'):
        result[key]=sum(row.get(key,0) for row in sources)
    from collections import Counter
    reasons=Counter()
    for row in sources:reasons.update(row.get('fallback_reasons',{}))
    result['fallback_reasons']=dict(reasons)
    return result
