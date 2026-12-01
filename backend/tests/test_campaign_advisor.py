from copy import deepcopy
from types import SimpleNamespace as NS
import pytest
import ai_log
from agent_runtime.campaign_budget import CampaignBudget,MODEL,SONNET_MODEL,OPUS_MODEL
from agent_runtime.campaign_advisor import CampaignAdvisorProvider
from agent_runtime.evaluation_budget import EvaluationLimit


def row(kind='message',model=None,output=700):
    return dict(type=kind,model=model,input_tokens=1000,output_tokens=output,
                cache_creation_input_tokens=0,cache_read_input_tokens=0)


def usage(advisor=SONNET_MODEL):
    rows=[row(),row('advisor_message',advisor,1024),row()]
    return {**{k:sum(r[k]for r in rows if r['type']=='message') for k in
        ('input_tokens','output_tokens','cache_creation_input_tokens','cache_read_input_tokens')},'iterations':rows}


@pytest.mark.parametrize('advisor',[SONNET_MODEL,OPUS_MODEL])
def test_native_prices_each_iteration_once_and_accepts_aggregate_over_per_iteration_cap(tmp_path,advisor):
    b=CampaignBudget(tmp_path/'ledger.json');legacy=b.reserve(1000,1000)
    identifier=b.reserve_advisor(1000,768,advisor,1024);u=usage(advisor)
    assert u['output_tokens']>768
    b.settle_advisor(identifier,u);s=b.status()
    expected=.0009+(.01224 if advisor==SONNET_MODEL else .02448)
    assert s['spent_usd']==pytest.approx(expected)
    assert len(s['usage'])==3 and not s['stopped']
    assert list(s['pending'])==[legacy]
    assert s['max_prompt_tokens']==1000


@pytest.mark.parametrize('bad',['missing','wrong_model','wrong_executor','second_advisor','excess_output','wrong_total'])
def test_native_unknown_or_inconsistent_billing_retains_whole_hold_and_stops(tmp_path,bad):
    b=CampaignBudget(tmp_path/'ledger.json');identifier=b.reserve_advisor(1000,768,SONNET_MODEL,1024);u=usage()
    if bad=='missing':u.pop('iterations')
    if bad=='wrong_model':u['iterations'][1]['model']=OPUS_MODEL
    if bad=='wrong_executor':u['iterations'][0]['model']=SONNET_MODEL
    if bad=='second_advisor':u['iterations'].append(row('advisor_message',SONNET_MODEL,1024))
    if bad=='excess_output':u['iterations'][1]['output_tokens']=1025
    if bad=='wrong_total':u['input_tokens']+=1
    before=b.status()['pending'][identifier];b.settle_advisor(identifier,u);s=b.status()
    assert s['stopped'] and s['pending'][identifier]==before and s['spent_usd']==0


def test_native_usage_observability_keeps_nested_model_cost_without_double_counting():
    u=usage();observed=ai_log._usage_dict(u)
    assert observed['iterations'][1]['model']==SONNET_MODEL
    assert ai_log._cost_usd(MODEL,observed)==pytest.approx(.01314)
    cached={**row('advisor_message',SONNET_MODEL,0),'input_tokens':0,'cache_read_input_tokens':1000000}
    assert ai_log._cost_usd(SONNET_MODEL,cached)==pytest.approx(.1)


def test_stream_stops_a_second_advisor_before_execution_and_options_preserve_cap(tmp_path,monkeypatch):
    from agent_runtime import runs
    monkeypatch.setattr(runs,'current_id',lambda:'run-test')
    executed=[]
    class Inner:
        def __enter__(self):return self
        def __exit__(self,*args):pass
        def __iter__(self):
            for identifier in ['first','second']:
                yield NS(type='content_block_start',content_block=NS(type='server_tool_use',name='advisor',id=identifier))
                executed.append(identifier)
        def get_final_message(self):raise AssertionError('aborted stream must not settle')
    class Messages:
        def count_tokens(self,**kwargs):return NS(input_tokens=1000)
        def stream(self,**kwargs):return Inner()
    class Client:
        beta=NS(messages=Messages())
        def with_options(self,**kwargs):return self
    b=CampaignBudget(tmp_path/'ledger.json');provider=CampaignAdvisorProvider(Client(),b)
    with pytest.raises(EvaluationLimit):
        with provider.messages.stream(model=MODEL,max_tokens=768,messages=[])as stream:list(stream.text_stream)
    assert executed==['first'] and b.status()['held_usd']>0
    clone=provider.with_options(timeout=5)
    assert clone.state is provider.state
    prepared=clone.messages._prepare({'model':MODEL,'messages':[]})
    assert not any(t['name']=='advisor'for t in prepared['tools'])


def test_advisor_nudge_and_pending_resume_preserve_original_transcript(monkeypatch,tmp_path):
    from agent_runtime import runs
    monkeypatch.setattr(runs,'current_id',lambda:'run-nudge')
    class Client:
        beta=NS(messages=NS())
        def with_options(self,**kwargs):return self
    provider=CampaignAdvisorProvider(Client(),CampaignBudget(tmp_path/'ledger.json'))
    messages=[{'role':'user','content':'Review source.'},{'role':'assistant','content':[
        {'type':'server_tool_use','name':'advisor','id':'pending','input':{}}]}]
    before=deepcopy(messages);provider.state.observe('run-nudge','pending')
    prepared=provider.messages._prepare({'model':MODEL,'messages':messages})
    assert any(t['name']=='advisor'for t in prepared['tools'])
    messages.append({'role':'assistant','content':[{'type':'advisor_tool_result','tool_use_id':'pending',
        'content':{'type':'advisor_redacted_result','encrypted_content':'opaque-test'}}]})
    prepared=provider.messages._prepare({'model':MODEL,'messages':messages})
    assert not any(t['name']=='advisor'for t in prepared['tools'])
    assert messages[:2]==before
    assert prepared['messages'][0]==messages[0] and prepared['messages'][2:]==messages[1:]
    monkeypatch.setattr(runs,'current_id',lambda:'run-other')
    prepared=provider.messages._prepare({'model':MODEL,'messages':messages})
    assert 'Consult the available advisor once now' in prepared['messages'][1]['content']
    assert len(prepared['messages'])==len(messages)+1
    assert messages[:2]==before


@pytest.mark.parametrize('ttl',['5m','1h',None])
def test_advisor_cache_configuration_survives_client_options_and_pending_resume(monkeypatch,tmp_path,ttl):
    from agent_runtime import runs
    monkeypatch.setattr(runs,'current_id',lambda:'cache-run')
    class Client:
        beta=NS(messages=NS())
        def with_options(self,**kwargs):return self
    provider=CampaignAdvisorProvider(Client(),CampaignBudget(tmp_path/'ledger.json'),cache_ttl=ttl)
    clone=provider.with_options(timeout=5)
    args={'model':MODEL,'messages':[]}
    tool=clone.messages._prepare(args)['tools'][-1]
    assert tool.get('caching')==({'type':'ephemeral','ttl':ttl} if ttl else None)
    clone.state.observe('cache-run','pending')
    args['messages']=[{'role':'assistant','content':[{'type':'server_tool_use','name':'advisor','id':'pending','input':{}}]}]
    assert clone.messages._prepare(args)['tools'][-1].get('caching')==tool.get('caching')
    assert tool['max_uses']==1 and tool['max_tokens']==2048


def test_multi_consultation_run_requires_separate_reserved_requests_and_stops_at_cap(tmp_path,monkeypatch):
    from agent_runtime import runs
    monkeypatch.setattr(runs,'current_id',lambda:'multi-run')
    executed=[]
    class Inner:
        def __init__(self,ids):self.ids=ids
        def __enter__(self):return self
        def __exit__(self,*args):pass
        def __iter__(self):
            for identifier in self.ids:
                yield NS(type='content_block_start',content_block=NS(type='server_tool_use',name='advisor',id=identifier))
                executed.append(identifier)
    class Messages:
        ids=['a']
        def count_tokens(self,**kwargs):return NS(input_tokens=1000)
        def stream(self,**kwargs):return Inner(self.ids)
    messages=Messages()
    class Client:
        beta=NS(messages=messages)
        def with_options(self,**kwargs):return self
    b=CampaignBudget(tmp_path/'ledger.json')
    provider=CampaignAdvisorProvider(Client(),b,max_consultations=3)
    args={'model':MODEL,'max_tokens':768,'messages':[]}
    for identifier in ['a','b','c']:
        assert provider.messages._prepare(args)['tools'][-1]['name']=='advisor'
        assert provider.messages._prepare(args)['tools'][-1]['max_uses']==3
        messages.ids=[identifier]
        with provider.messages.stream(**args)as stream:list(stream.text_stream)
    assert not provider.messages._prepare(args)['tools']
    assert provider.with_options(timeout=5).state.max_consultations==3
    assert len(b.status()['pending'])==3 # interrupted/unsettled requests remain held
    # A new run cannot execute two consultations on a one-consultation reservation.
    monkeypatch.setattr(runs,'current_id',lambda:'other-run')
    messages.ids=['d','e']
    with pytest.raises(EvaluationLimit,match='per provider request'):
        with provider.messages.stream(**args)as stream:list(stream.text_stream)
    assert executed==['a','b','c','d']


def test_virtual_advisor_instruction_keeps_identical_prefix_as_tools_and_advice_accumulate(monkeypatch,tmp_path):
    from agent_runtime import runs
    monkeypatch.setattr(runs,'current_id',lambda:'stable-cache')
    class Client:
        beta=NS(messages=NS())
        def with_options(self,**kwargs):return self
    provider=CampaignAdvisorProvider(Client(),CampaignBudget(tmp_path/'ledger.json'),max_consultations=3)
    history=[{'role':'user','content':'Audit through completion.'},
             {'role':'assistant','content':[{'type':'tool_use','id':'read','name':'estimate_summary','input':{}}]},
             {'role':'user','content':[{'type':'tool_result','tool_use_id':'read','content':'evidence'}]}]
    before=deepcopy(history)
    first=provider.messages._prepare({'model':MODEL,'messages':history})['messages']
    provider.state.observe('stable-cache','advice1')
    history.extend([{'role':'assistant','content':[{'type':'server_tool_use','name':'advisor','id':'advice1','input':{}},
        {'type':'advisor_tool_result','tool_use_id':'advice1','content':{'type':'advisor_redacted_result','encrypted_content':'opaque-test'}}]},
        {'role':'user','content':'Additional checked evidence'}])
    later=provider.messages._prepare({'model':MODEL,'messages':history})['messages']
    assert later[:len(first)]==first
    assert history[:len(before)]==before
    provider.state.observe('stable-cache','advice2');provider.state.observe('stable-cache','advice3')
    exhausted=provider.messages._prepare({'model':MODEL,'messages':history})
    assert exhausted['messages']==later and not exhausted['tools']


def test_larger_advisor_output_is_reserved_and_survives_options(tmp_path,monkeypatch):
    from agent_runtime import runs
    monkeypatch.setattr(runs,'current_id',lambda:'output-cap')
    class Messages:
        def count_tokens(self,**kwargs):return NS(input_tokens=1000)
        def stream(self,**kwargs):
            assert kwargs['tools'][-1]['max_tokens']==4096
            return NS()
    class Client:
        beta=NS(messages=Messages())
        def with_options(self,**kwargs):return self
    b=CampaignBudget(tmp_path/'ledger.json')
    p=CampaignAdvisorProvider(Client(),b,advisor_output=4096).with_options(timeout=5)
    p.messages.stream(model=MODEL,max_tokens=768,messages=[])
    hold=next(iter(b.status()['pending'].values()))
    assert p.advisor_output==4096 and hold['advisor_output']==4096


def test_multi_advisor_declared_ceiling_is_reserved_even_with_stream_monitor(tmp_path):
    b=CampaignBudget(tmp_path/'ledger.json')
    one=b.reserve_advisor(1000,768,SONNET_MODEL,4096)
    three=b.reserve_advisor(1000,768,SONNET_MODEL,4096,3)
    holds=b.status()['pending']
    assert holds[three]['advisor_uses']==3 and holds[three]['usd']>2.5*holds[one]['usd']
    # Billing all declared advisor calls remains covered if disconnection cannot cancel them.
    u=usage();u['iterations'].extend([row('advisor_message',SONNET_MODEL,1024)]*2)
    b.settle_advisor(three,u)
    assert not b.status()['stopped'] and three not in b.status()['pending']
    assert one in b.status()['pending']


def test_native_advisor_reported_five_minute_cache_write_is_not_priced_as_one_hour(tmp_path):
    b=CampaignBudget(tmp_path/'ledger.json');identifier=b.reserve_advisor(1000,768,SONNET_MODEL,1024)
    u=usage();u['iterations'][1]['cache_creation_input_tokens']=1000
    u['iterations'][1]['cache_creation']={'ephemeral_5m_input_tokens':1000,'ephemeral_1h_input_tokens':0}
    b.settle_advisor(identifier,u);s=b.status()
    assert s['spent_usd']==pytest.approx(.0009+.01224+.0025)
    assert s['usage'][1]['cache_creation_1h_input_tokens']==0
    assert not s['stopped'] and not s['pending']


def test_executor_only_hold_rejects_any_unrequested_advisor_iteration(tmp_path):
    b=CampaignBudget(tmp_path/'ledger.json')
    identifier=b.reserve_advisor(1000,768,OPUS_MODEL,1024,0)
    hold=b.status()['pending'][identifier]
    assert hold['advisor_uses']==0 and hold['usd']<.2
    b.settle_advisor(identifier,usage(OPUS_MODEL))
    assert b.status()['stopped'] and b.status()['pending'][identifier]==hold


def test_exhausted_stream_reserves_only_executor_but_pending_advice_keeps_full_hold(tmp_path,monkeypatch):
    from agent_runtime import runs
    monkeypatch.setattr(runs,'current_id',lambda:'used-run')
    class Messages:
        def count_tokens(self,**kwargs):return NS(input_tokens=1000)
        def stream(self,**kwargs):return NS()
    class Client:
        beta=NS(messages=Messages())
        def with_options(self,**kwargs):return self
    b=CampaignBudget(tmp_path/'ledger.json');p=CampaignAdvisorProvider(Client(),b,advisor=OPUS_MODEL)
    p.state.observe('used-run','advice')
    pending=[{'role':'assistant','content':[{'type':'server_tool_use','name':'advisor','id':'advice','input':{}}]}]
    p.messages.stream(model=MODEL,max_tokens=768,messages=pending)
    complete=[{'role':'assistant','content':[*pending[0]['content'],{'type':'advisor_tool_result','tool_use_id':'advice','content':{}}]}]
    p.messages.stream(model=MODEL,max_tokens=768,messages=complete)
    holds=list(b.status()['pending'].values())
    assert holds[0]['advisor_uses']==1 and holds[1]['advisor_uses']==0
    assert holds[0]['usd']>10*holds[1]['usd']


def test_executor_only_success_preserves_unrelated_unknown_hold(tmp_path):
    b=CampaignBudget(tmp_path/'ledger.json');unknown=b.reserve(1000,1000)
    identifier=b.reserve_advisor(1000,768,OPUS_MODEL,1024,0)
    message=row();u={**{k:message[k] for k in ('input_tokens','output_tokens','cache_creation_input_tokens','cache_read_input_tokens')},'iterations':[message]}
    b.settle_advisor(identifier,u)
    state=b.status()
    assert not state['stopped'] and set(state['pending'])=={unknown}
    assert state['spent_usd']==pytest.approx(.00045)
