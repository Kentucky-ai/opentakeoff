#!/usr/bin/env python3
"""Replay the paid-extractor input boundary with a real private source generation.

The provider and human review are scripted controls. Raw text stays in the
external output directory; the receipt proves input routing, not interpretation
accuracy or measured API savings.
"""
from pathlib import Path
import argparse
import base64
import hashlib
import json
import os
import shutil
import sys
import time
from unittest.mock import patch

ROOT=Path(__file__).resolve().parents[1]


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--source',type=Path,required=True)
    parser.add_argument('--generation',type=Path,required=True)
    parser.add_argument('--output',type=Path,required=True)
    args=parser.parse_args()
    if args.output.resolve().is_relative_to(ROOT):parser.error('Private artifacts must remain outside this checkout')
    os.environ.update(OTP_COLLAB_STORE='files',OTP_MULTI_REPLICA='0')
    sys.path.insert(0,str(ROOT/'backend'))
    import config,store,project_scope
    from specifications import extraction,requirements,storage
    from specifications.contracts import Generation,digest
    from specifications.pipeline import file_hash
    from specifications.reads import context_ids
    from modules.estimator_guide import pipeline
    generation=Generation.model_validate_json(args.generation.read_text())
    if file_hash(args.source)!=generation.source_sha256:parser.error('Source does not match retained generation')
    args.output.mkdir(parents=True,exist_ok=True);config.WORKSPACE_DIR=args.output;store.PROJECTS_DIR=args.output/'projects'
    directory=store.PROJECTS_DIR/'fixture';(directory/'source').mkdir(parents=True,exist_ok=True)
    shutil.copyfile(args.source,directory/'source'/'manual.pdf')
    drawing=b'%PDF-fictional drawing control';(directory/'source'/'drawing.pdf').write_bytes(drawing)
    (directory/'project.json').write_text(json.dumps({'id':'fixture','name':'Fictional boundary replay','owner':'Fixture reviewer','source_files':[
        {'name':'manual.pdf','kind':'spec','sha256':generation.source_sha256,'bytes':generation.source_bytes},
        {'name':'drawing.pdf','kind':'plan','sha256':hashlib.sha256(drawing).hexdigest(),'bytes':len(drawing)}]}))
    storage.publish('fixture',generation)
    by_id={row.id:row for row in generation.clauses};selected=None
    for row in generation.clauses:
        identifiers=[row.id,*context_ids(generation,row.id)]
        clauses=[by_id[i] for i in identifiers]
        if len(clauses)<=12 and all(0<len(c.text_raw)<=4000 and not c.references for c in clauses) and sum(len(c.text_raw.encode()) for c in clauses)<=8000:
            selected=clauses;break
    if not selected:parser.error('No bounded self-contained structural control found')
    package=project_scope.active_package(store.get_project('fixture'))
    request=requirements.ProposeRequest(work_package_id=package['id'],work_package_stamp=digest(package),
        interpretation='Scripted test interpretation; not a construction finding.',category='other',operation_id='boundary-fixture',
        spans=[{'source_sha256':generation.source_sha256,'generation_id':generation.id,'clause_id':c.id,'start_offset':0,'end_offset':len(c.text_raw),'quote':c.text_raw} for c in selected])
    user={'name':'Fixture reviewer','role':'precon_manager'}
    record=requirements.propose('fixture',request,user)
    requirements.review('fixture',record['id'],requirements.ReviewRequest(decision='accepted',base_revision=1,
        note='Scripted boundary control, not independent human review.',checked_original=True,operation_id='scripted-review'),user)
    calls=[]
    def provider(blocks,*args,**kwargs):
        calls.append({'document_count':sum(b['type']=='document' for b in blocks),
            'only_drawing_pdf':all(b['source']['data']==base64.b64encode(drawing).decode() for b in blocks if b['type']=='document'),
            'specification_context_bytes':sum(len(b['text'].encode()) for b in blocks if b['type']=='text')})
        return {'scope_items':[],'spec_lines':[],'finish_schedule':[]}
    start=time.monotonic()
    with patch('reading.model_inputs.prepare_model_inputs',lambda rows,pid:(rows,{})),patch.object(pipeline,'_expand_oversized',lambda rows:rows),patch.object(pipeline,'_should_triage',lambda rows:False),patch.object(pipeline,'_extract_once_uncached',provider),patch.object(pipeline,'_call_extraction',provider):
        model=pipeline.run_extraction('fixture',do_crossref=True)
    report={'schema':'opentakeoff.spec_extraction_replay.v1','source_sha256':generation.source_sha256,'generation_id':generation.id,
        'original_pages':generation.page_count,'selected_clauses':len(selected),'scripted_provider_requests':calls,
        'seconds':round(time.monotonic()-start,3),'retained_cited_requirements':len(model.spec_lines),
        'partial_review_disclosed':any(f.id=='specification-partial-review' for f in model.flags),
        'generative_provider_calls':0,'human_review':'scripted_control','independent_accuracy_evaluated':False,
        'code_hashes':{name:file_hash(ROOT/name) for name in ['backend/specifications/extraction.py','backend/modules/estimator_guide/pipeline.py', 'scripts/specification_extraction_benchmark.py']}}
    (args.output/'receipt.json').write_text(json.dumps(report,indent=2)+'\n')
    print(json.dumps(report))


if __name__=='__main__':main()
