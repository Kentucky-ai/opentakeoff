#!/usr/bin/env python3
"""Verify inspected note-scope controls through authenticated and model-bound reads.

Run against completed native corpus snapshots; source PDFs and raw graphs stay
external. This checks selected links and rejects unsupported cross-table targets,
not semantic applicability or live-model understanding.
"""
import argparse
import gzip,hashlib,json,os,subprocess,sys
from pathlib import Path
from unittest.mock import patch
parser=argparse.ArgumentParser(description=__doc__)
for name in ('manifest','controls','before','after','work-root','sources','output'):
    parser.add_argument('--'+name,type=Path,required=True)
parser.add_argument('--control-prefix',action='append',required=True)
parser.add_argument('--model-limit',type=int,default=6000)
args=parser.parse_args()
if args.model_limit<256:parser.error('--model-limit must be at least 256')
root=Path(__file__).resolve().parents[1];work=args.work_root.resolve()
os.environ.update(SPLINE_WORKSPACE=str(work),OTP_READ_ODL='off',OTP_READ_OCR='off',OTP_READ_VECTORGRID='on',OTP_READ_VISIBLE='on',OTP_READ_INK='off',OTP_READ_DWG='off',OTP_ROOMS_ENGINE='off',OTP_LINEAR_ENGINE='off',OTP_SYMBOL_LEGEND='off',OTP_READING_PYTHON=sys.executable)
sys.path[:0]=[str(root/'backend'),str(root/'scripts')]
import main,plan_index,store,users,config,agent_tools
from fastapi.testclient import TestClient
from reading import source_links as links
from check_drawing_links_corpus import evaluate,selected
controls_path=args.controls;controls=json.loads(controls_path.read_text())
controls=[c for c in controls['checks'] if c['id'].startswith(tuple(args.control_prefix))]
assert controls,'No selected source controls'
manifest=json.loads(args.manifest.read_text());receipts=[]
config.ROSTER['Corpus Review Manager']='precon_manager'
seat = {'name': 'Corpus Review Manager', 'role': 'precon_manager', 'email': 'reviewer@example.invalid', 'pw': ''}
client=TestClient(main.app);client.cookies.set('spline_session',users.make_token(seat['name'], seat=seat))
for sha in dict.fromkeys(c['sha256']for c in controls):
    source=next(s for s in manifest['sources']if s['sha256']==sha)
    assert hashlib.sha256((args.sources/source['filename']).read_bytes()).hexdigest()==sha
    pid=json.loads((work/'identities'/f'{sha}.json').read_text())['id']
    graph=plan_index.graph(store.PROJECTS_DIR/pid)['source_links'];nodes={n['id']:n for n in graph['nodes']}
    snapshot=json.loads(gzip.decompress((args.after/sha/'graph.json.gz').read_bytes()))['source_links']
    assert graph==snapshot
    applicable=[c for c in controls if c['sha256']==sha];checks=evaluate(graph,applicable,source['filename']);assert all(c['passed']for c in checks),checks
    api=[]
    for c in applicable:
        if not c.get('edge') or c.get('edges_count')==0:continue
        for n in nodes.values():
            if not selected(n,c['selector'],source['filename']):continue
            outgoing=links._query_lookup(graph)[1][n['id']]
            edges=[(i,e)for i,e in enumerate(outgoing)if all(e.get(k)==v for k,v in c['edge'].items()if k!='target')]
            assert len(edges)==1
            position,expected=edges[0]
            params={'node_id':n['id'],'limit':1,'relationship_offset':position,'relationship_limit':1,'target_limit':1}
            with patch('otp_users.load', return_value=[seat]):
                response=client.get(f'/api/projects/{pid}/reading/source-links',params=params)
            payload=response.json();assert response.status_code==200 and not payload.get('linked_source_mismatch')
            from agent_runtime.result_projection import source_coverage
            model=agent_tools.result_text(payload,args.model_limit);assert len(model)<=args.model_limit
            packet=json.loads(model);root_node=packet['entries'][0]
            assert root_node['text']==n['text'] and root_node['source_sha256']==sha
            observed=root_node['relationships'][0];assert observed['id']==expected['id']
            for field in ('status','applicability','reference_location','reference_text','reference_bbox','candidate_ids','unresolved_reason'):
                if field in expected:assert observed.get(field)==expected[field],field
            assert [t['id']for t in observed['targets']]==expected['targets']
            for t in observed['targets']:
                assert t['text']==nodes[t['id']]['text'] and t['source_sha256']==sha
            api.append({'control_id':c['id'],'root_id':n['id'],'relationship_id':expected['id'],'status':observed['status'],
                'target_ids':expected['targets'],'candidate_ids':expected.get('candidate_ids',[]),'api_status':response.status_code,
                'api_compact_chars':len(json.dumps(payload,separators=(',',':'))),
                'after_diagnostic_compaction_chars':len(json.dumps({**payload,'coverage':source_coverage(payload.get('coverage'))},ensure_ascii=False,separators=(',',':'))),
                'model_chars':len(model),'model_allowance_chars':args.model_limit,'model_source_text_exact':True,'model_target_text_exact':True,'model_scope_metadata_exact':True})
    receipts.append({'filename':source['filename'],'source_sha256':sha,'controls':checks,'authenticated_model_checks':api})
audits={}
for name,snapshot_root in (('before',args.before),('after',args.after)):
    flagged=[]
    for source in manifest['sources']:
        g=json.loads(gzip.decompress((snapshot_root/source['sha256']/'graph.json.gz').read_bytes()))['source_links']
        ns={n['id']:n for n in g['nodes']};owners={}
        for e in g['links']:
            if e['kind']=='table_note':
                for target in e['targets']:owners.setdefault(target,set()).add(e['source'])
        for e in g['links']:
            n=ns[e['source']]
            if e['kind']!='note_reference' or e['basis']!='sheet_local_marker' or e['status']!='resolved' or n['kind']!='cell':continue
            targets=[t for t in e['targets'] if owners.get(t) and n.get('table_id') not in owners[t]]
            if targets:flagged.append({'source_sha256':source['sha256'],'sheet':n['sheet'],'source_id':n['id'],'relationship_id':e['id'],'target_ids':targets})
    audits[name]={'unsupported_resolved_owned_cell_links':len(flagged),'locations':flagged}
assert audits['after']['unsupported_resolved_owned_cell_links']==0
receipt={'schema':'opentakeoff.original_note_scope_delivery.v1','engine_commit':subprocess.check_output(['git','rev-parse','HEAD'],cwd=root,text=True).strip(),
    'controls_sha256':hashlib.sha256(controls_path.read_bytes()).hexdigest(),'documents':receipts,'paid_provider_calls':0,
    'ownership_audit':audits,'live_model_interpretation_tested':False,'recall_certified':False,'applicability_verified':False}
args.output.parent.mkdir(parents=True,exist_ok=True)
args.output.write_text(json.dumps(receipt,indent=2)+'\n')
print(json.dumps({'ownership_audit':{k:v['unsupported_resolved_owned_cell_links']for k,v in audits.items()},'source_controls':sum(len(r['controls'])for r in receipts),'authenticated_model_checks':sum(len(r['authenticated_model_checks'])for r in receipts)}))
