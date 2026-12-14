#!/usr/bin/env python3
"""External-corpus upload → queue → real local parser → checked-quote replay.

No raw source text enters the receipt. No model providers are called. This is
routing/coverage evidence, not independently graded OCR or interpretation.
"""
from pathlib import Path
import argparse,json,os,sys,time,hashlib,shutil
from unittest.mock import patch
ROOT=Path(__file__).resolve().parents[1]


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--source',type=Path,action='append',required=True)
    parser.add_argument('--output',type=Path,required=True)
    parser.add_argument('--seed-cache',type=Path,action='append',default=[])
    args=parser.parse_args()
    if args.output.resolve().is_relative_to(ROOT):parser.error('Keep corpus artifacts outside the checkout')
    os.environ.update(OTP_COLLAB_STORE='files',OTP_MULTI_REPLICA='0')
    os.environ.pop('DATABASE_URL',None)
    os.environ.pop('OTP_SPEC_EMBEDDING_MODEL_DIR',None)
    sys.path.insert(0,str(ROOT/'backend'))
    import config,store,main as app,background_jobs,users
    from fastapi.testclient import TestClient
    from specifications import storage,intake
    args.output.mkdir(parents=True,exist_ok=True)
    config.WORKSPACE_DIR=args.output;store.PROJECTS_DIR=args.output/'projects'
    roster={'Fixture reviewer':'precon_manager'}
    config.ROSTER=dict(roster)
    project=store.PROJECTS_DIR/'fixture';project.mkdir(parents=True,exist_ok=True)
    (project/'project.json').write_text(json.dumps({'id':'fixture','name':'Fictional replay','owner':'Fixture reviewer','source_files':[]}))
    for cache in args.seed_cache:shutil.copytree(cache,project/'specifications'/'parser_cache',dirs_exist_ok=True)
    code_hashes={name:hashlib.sha256((ROOT/name).read_bytes()).hexdigest() for name in [
        'backend/main.py','backend/jobs.py','backend/specifications/intake.py','backend/specifications/service.py',
        'backend/specifications/pipeline.py','backend/specifications/worker.py','scripts/specification_upload_benchmark.py']}
    client=TestClient(app.app)
    reports=[]
    seats = [{'name': 'Fixture reviewer', 'role': 'precon_manager', 'email': 'reviewer@example.invalid', 'pw': ''}]
    with patch('otp_users.load', return_value=seats),patch.object(background_jobs,'wake_worker',lambda:None),patch.object(app.plan_index,'schedule',lambda *a:None):
        client.cookies.set('spline_session',users.make_token('Fixture reviewer'))
        for number,path in enumerate(args.source):
            payload=path.read_bytes();chunk=4*1024*1024;total=(len(payload)+chunk-1)//chunk
            for i in range(total):
                result=client.post('/api/projects/fixture/upload-chunk',data={'upload_id':f'source-{number}','name':f'A{number+1}.pdf','index':str(i),'total':str(total),'document_type':'specification'},files={'chunk':('chunk',payload[i*chunk:(i+1)*chunk])})
                result.raise_for_status()
            sha=hashlib.sha256(payload).hexdigest()
            reports.append({'source_sha256':sha,'upload_bytes':len(payload),'chunks':total})
        for report in reports:
            job=background_jobs.claim('upload-replay','spec')   # specification indexing has its own lane
            if not job:raise RuntimeError('Missing automatic indexing job')
            started=time.monotonic();background_jobs.execute(job)
            state=intake.state('fixture',report['source_sha256'])
            if state.get('state') not in ('ready','partial'):raise RuntimeError('Indexing failed: '+state.get('message','unknown'))
            generation=storage.load('fixture',report['source_sha256'])
            clause=next(c for c in generation.clauses if 0<len(c.text_raw)<=1000)
            quote=client.get('/api/projects/fixture/specifications/quote',params={'source_sha256':generation.source_sha256,'generation_id':generation.id,'clause_id':clause.id,'quote':clause.text_raw})
            quote.raise_for_status()
            report.update(seconds=round(time.monotonic()-started,3),index_state=state['state'],pages=generation.page_count,
                page_routes={route:sum(p.route==route for p in generation.pages) for route in {p.route for p in generation.pages}},
                page_states={state:sum(p.status==state for p in generation.pages) for state in {p.status for p in generation.pages}},
                coverage=generation.coverage_summary(),quote_verified=bool(quote.json()['verified_quote']),
                generation_id=generation.id)
            print(json.dumps(report),flush=True)
    receipt={'schema':'opentakeoff.spec_upload_replay.v1','sources':reports,'reader_cache_seeded':bool(args.seed_cache),
             'generative_provider_calls':0,'independent_accuracy_evaluated':False,'code_hashes':code_hashes}
    (args.output/'receipt.json').write_text(json.dumps(receipt,indent=2)+'\n')


if __name__=='__main__':main()
