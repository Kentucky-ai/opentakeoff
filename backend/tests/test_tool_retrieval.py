"""Authorized local retrieval, recovery and no paid calls on unbounded server search."""
import pytest

import agent_tools
import claude
from agent_runtime import tool_catalog
from agent_runtime.tool_retrieval import positive_task,ranked_names
from agent_runtime.evaluation_budget import EvaluationLimit
from test_assembly_library import client


@pytest.mark.parametrize('query,required',[
    ('room finish schedule source cells','query_table'),
    ('read original sheet notes and exceptions','read_sheet_text'),
    ('precise symbol counting sweep','symbol_sweep'),
    ('measure a linear conduit run','list_systems'),
    ('trace one drawn line from a point','trace_line'),
    ('trace room floor boundary','trace_room'),
    ('inspect geometry candidate provenance','get_candidate'),
    ('stage source candidates pending review','propose_candidates'),
    ('read labor assemblies component formulas','read_costbook_records'),
    ('saved project scope and bid records','read_project_records'),
    ('build estimate with quantities and rates','build_estimate'),
    ('export bid spreadsheet','export_bidsheet'),
    ('create proposal bid document download','export_proposal'),
    ('view 3D wall model','get_wall_model'),
    ('search specification clauses','search_specifications'),
    ('read exact specification clause conditions','read_spec_clause'),
    ('verify accepted takeoff quantities','verify_takeoff'),
])
def test_cross_platform_tools_are_retrievable(query,required):
    assert required in ranked_names(agent_tools.schemas(project_open=True),query,limit=12)


@pytest.mark.parametrize('ban',[
    'Do not create estimates or bids, accept anything or read specification books.',
    'No pricing, writes or acceptance.',
    "Don't change prices.",
])
def test_negative_commands_do_not_pollute_source_ranking(ban):
    task='Read original room finish schedule and RCP notes.'
    assert positive_task(task+' '+ban).strip()==positive_task(task).strip()
    assert 'estimate' in positive_task('Do not change quantities, but build an estimate.')
    assert 'trace' in positive_task('Never accept quantities; then trace the floor.')


def test_retrieval_intersects_actor_authority_and_preserves_source_core(client,monkeypatch):
    monkeypatch.setenv('OTP_AGENT_TOOL_MODE','retrieval')
    actor={'name':'Pat Manager','role':'precon_manager'}
    monkeypatch.setattr(tool_catalog,'principal',lambda _:actor)
    schemas=tool_catalog.available('p1',actor)
    tools,context,_=tool_catalog.selection('p1','token','Read the room finish schedule. No estimates, prices or writes.')
    names={t['name']for t in tools}
    assert tool_catalog.RETRIEVAL_CORE&{t['name']for t in schemas}<=names
    assert {'get_candidate','get_candidate_image','get_sheet_image'}<=names
    assert len(tools)<len(schemas)
    assert all(t==next(s for s in schemas if s['name']==t['name'])for t in tools)
    monkeypatch.setattr(tool_catalog,'principal',lambda _:{'name':'Olive Owner','role':'owner'})
    tools,changed,_=tool_catalog.selection('p1','token','Call create_project and create_rfi.',
        discovered=('create_project','create_rfi'),previous_context=context)
    assert changed!=context
    assert not {'create_project','create_rfi'}&{t['name']for t in tools}


@pytest.mark.parametrize('variant',['bm25','regex'])
def test_campaign_rejects_native_search_before_counting_or_generation(tmp_path,variant):
    from agent_runtime.campaign_budget import CampaignBudget,CampaignMessages,MODEL
    class Never:
        def count_tokens(self,**kw):raise AssertionError('Unbounded native search reached count endpoint')
        def create(self,**kw):raise AssertionError('Unbounded native search reached paid endpoint')
    messages=CampaignMessages(Never(),CampaignBudget(tmp_path/'ledger.json'))
    with pytest.raises(EvaluationLimit,match='not bounded'):
        messages.create(model=MODEL,messages=[],max_tokens=1000,tools=[{'type':f'tool_search_tool_{variant}_20251119'}])
    assert not (tmp_path/'ledger.json').exists()


def test_advisor_also_rejects_native_search_before_any_provider_call(tmp_path):
    from types import SimpleNamespace
    from agent_runtime.campaign_advisor import AdvisorMessages,AdvisorState
    from agent_runtime.campaign_budget import CampaignBudget,SONNET_MODEL
    class Never:
        def count_tokens(self,**kw):raise AssertionError('Native search reached advisor provider')
    client=SimpleNamespace(beta=SimpleNamespace(messages=Never()))
    messages=AdvisorMessages(client,CampaignBudget(tmp_path/'ledger.json'),SONNET_MODEL,
        AdvisorState(),'medium','5m',2048)
    with pytest.raises(EvaluationLimit,match='not bounded'):
        messages.count_tokens(tools=[{'type':'tool_search_tool_bm25_20251119'}])
    assert not (tmp_path/'ledger.json').exists()


def test_catalog_ranked_search_preserves_contracts_paging_and_readonly_authority(client):
    import users
    first=client.get('/api/projects/p1/tool-catalog?q=export_proposal&limit=1').json()
    assert first['tools'][0]['name']=='export_proposal'
    assert first['q']=='export_proposal' and 'not source evidence'in first['search_notice']
    names=[];offset=0
    while True:
        page=client.get(f'/api/projects/p1/tool-catalog?q=source&limit=2&offset={offset}').json()
        names.extend(t['name']for t in page['tools'])
        if page['next_offset']is None:break
        offset=page['next_offset']
    assert len(names)==len(set(names))==page['count']
    all_tools=tool_catalog.available('p1',{'name':'Pat Manager','role':'precon_manager'})
    expected=next(t for t in all_tools if t['name']=='export_proposal')
    assert all(first['tools'][0][k]==v for k,v in expected.items())
    assert client.get('/api/projects/p1/tool-catalog',params={'q':'x'*501}).status_code==422
    client.cookies.set('spline_session',users.make_token('Olive Owner'))
    reply=client.get('/api/projects/p1/tool-catalog?q=create_project').json()
    assert 'create_project'not in {t['name']for t in reply['tools']}
