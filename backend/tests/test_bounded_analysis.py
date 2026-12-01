"""A stuck CPU analysis is killed and its completed candidates survive."""
import json
import subprocess
import sys
import time
import pytest
import bounded_analysis


@pytest.mark.parametrize('worker',['analysis_rooms','analysis_operations'])
def test_pipe_workers_do_not_boot_the_web_application(worker,monkeypatch,tmp_path):
    """Route registration must not consume a bounded geometry worker's deadline."""
    import importlib
    import geometry_conversation
    import sheet_image
    monkeypatch.setitem(sys.modules,'main',None)  # Any web-app import fails.
    monkeypatch.setattr(sheet_image,'extract_sheet_text',lambda *a,**k:{'lines':[],'page_pt':[200,100]})
    monkeypatch.setattr(sheet_image,'extract_sheet_vectors',lambda *a,**k:{'segs':[]})
    seen=[]
    def converse(node,mode,job,fetch,**kw):
        seen.append((mode,job,kw))
        assert fetch([0,0,1,1],[])=={'segs':[]}
        return {'rooms':[],'coverage':{'labels_total':0}}
    monkeypatch.setattr(geometry_conversation,'converse',converse)
    request={'source_dir':str(tmp_path),'annotations':{},'upp':.05,
        'partial_path':str(tmp_path/'partial.json'),
        'body':{'engine':'flood','sheet_id':'plan.pdf','min_area_sf':None,
                'sensitivity':None,'rooms':None,'max_rooms':10,'region':None}}
    if worker=='analysis_operations':request.update(operation='conversation',mode='detect-rooms',job={},sheet_key='plan.pdf',timeout=20)
    result=importlib.import_module(worker).run(request)
    assert result['rooms']==[] and seen[0][0]=='detect-rooms'


def program(monkeypatch,script):
    original=subprocess.Popen
    children=[]
    def launch(command,**kwargs):
        if command[0] == '/bin/ps':
            return original(command, **kwargs)  # macOS resident-tree monitor, not a test worker
        assert 'ANTHROPIC_API_KEY' not in kwargs['env']
        child=original([sys.executable,'-c',script],**kwargs);children.append(child);return child
    monkeypatch.setattr(bounded_analysis.subprocess,'Popen',launch)
    return children


def test_timeout_reaps_the_worker_and_returns_finished_candidates(monkeypatch):
    children=program(monkeypatch,'''import json,sys,time
from pathlib import Path
request=json.load(sys.stdin)
Path(request['partial_path']).write_text(json.dumps({'rooms':[{'room':'fictional'}],
 'coverage':{'analyzed_fraction':.25}}))
while True:time.sleep(.01)
''')
    started=time.monotonic();result=bounded_analysis.run({},timeout=.3)
    assert time.monotonic()-started<3
    assert children[0].poll() is not None
    assert result['partial'] and result['reason']=='timeout'
    assert result['rooms']==[{'room':'fictional'}]
    assert result['coverage']['analyzed_fraction']==.25
    assert 'smaller region' in result['next']


def test_invalid_engine_reply_is_a_specific_failure_with_a_manual_next_step(monkeypatch):
    program(monkeypatch,"print('not JSON')")
    result=bounded_analysis.run({},timeout=2)
    assert result['partial'] and result['reason']=='invalid_result'
    assert result['rooms']==[] and result['coverage']['analyzed_fraction']==0
    assert 'manually' in result['next']


def test_failed_symbol_worker_discloses_unavailable_seed_and_keeps_requested_engine(monkeypatch):
    program(monkeypatch, "print('not JSON')")
    result = bounded_analysis.run({'tool': 'symbol_sweep', 'job': {'wire': {'engine': 'v2', 'affine': True}}}, timeout=2)
    assert result['partial'] and result['reason'] == 'invalid_result'
    assert result['seed']['measurement_available'] is False
    assert result['seed']['engine'] == 'v2' and result['seed']['affine'] is True
    assert 'do not establish a thin or invalid seed' in result['message']
    import agent_tools
    summary = agent_tools.summarize('symbol_sweep', {}, {'json': result})
    assert 'Precise (beta)' in summary and 'partial' in summary
    assert 'no complete count' in summary and 'Standard' not in summary
