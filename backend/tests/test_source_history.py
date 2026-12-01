"""Compaction retains exact source facts and canonical records before final answers."""
import json
from copy import deepcopy
from types import SimpleNamespace

import pytest

from agent_runtime.source_history import retains_evidence
from agent_runtime.evaluation_budget import EvaluationLimit


def source():
    return {'model_view':'cited_table_cells','coverage':{'complete':False,'failed':[{'reason':'unread_grid_region'}]},
        'tables':[{'sheet':'drawings.pdf#7','columns':['KEY','SIZE'],
                   'rows':[{'key':'F-7','section':'FLOORING','values':{'KEY':'F-7','SIZE':''},
                            'cell_boxes':[[.1,.2,.2,.3],[.2,.2,.3,.3]]}]}],
        'sheet_context':{'notes':[{'text':'UNLESS NOTED OTHERWISE. '+('Original source condition. '*100)}]}}


@pytest.mark.parametrize('change',['note','revision','sheet'])
def test_changed_source_packet_or_source_identity_never_shares_reference(change):
    from agent_runtime.source_history import duplicate_source_packets
    a=source();b=source()
    a.update(sheet='drawings.pdf#7',source_sha256='version-a')
    b.update(sheet='drawings.pdf#7',source_sha256='version-a')
    if change=='note':b['sheet_context']['notes'][0]['text']+=' EXCEPT ROOM 108.'
    elif change=='revision':b['source_sha256']='version-b'
    else:b['sheet']='drawings.pdf#8'
    messages=[{'role':'user','content':[{'type':'tool_result','tool_use_id':tool,'content':json.dumps(value)}]}
              for tool,value in [('old',a),('new',b)]]
    assert list(duplicate_source_packets(messages))==[]


@pytest.mark.parametrize('payload',[
    {'schema':'spline.takeoff_canvas.v1','project_id':'p','sheets':[{'sheet_id':'drawing.pdf#1',
      'units_per_px':2/27,'scale_origin':{'confirmed':True,'selected_label':'3/32" = 1\'-0"'}}]},
    {'schema':'opentakeoff.project_records.v1','rev':3,'records':[{'scope':'actual saved scope'}]},
    {'schema':'opentakeoff.costbook_records.v1','records':[{'formula':'area_sf / coverage'}]},
    {'schema':'opentakeoff.assistant_notes.v1','source_sha256':'checked','text':'Saved estimator direction.'},
    {'source_sha256':'checked','clause':{'text':'Provide material except in wet rooms.'}},
    {'sheet':'drawings.pdf#7','lines':[{'text':'EXCEPT WHERE INDICATED','bbox':[.1,.2,.3,.4]}]},
    {'indexed_rows':[{'row':{'cells':{'BASE':{'text':'','bbox':[.1,.2,.3,.4]}}}}]},
])
def test_other_exact_evidence_is_retained(payload):
    assert retains_evidence(json.dumps(payload))


@pytest.mark.parametrize('payload',[None,{},[],{'tables':None,'sheet_context':None,'matches':None},
    {'tables':{'unexpected':'shape'},'matches':4}, {'summary_only':True,**source()},
    {'count':0,'coverage':{'complete':False}}, {'model_view':'cited_table_cells','tables':[]}])
def test_unusable_or_summary_payloads_do_not_become_positive_evidence(payload):
    assert not retains_evidence(json.dumps(payload))


