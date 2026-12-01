import json
from concurrent.futures import ThreadPoolExecutor
import pytest
from agent_runtime.campaign_budget import CampaignBudget
from agent_runtime.evaluation_budget import EvaluationLimit


def usage(**kw):
    return dict(input_tokens=1000,output_tokens=200,cache_creation_input_tokens=0,cache_read_input_tokens=0,**kw)


def test_separate_ten_dollar_allowance_restarts_without_resetting_history(tmp_path):
    old=CampaignBudget(tmp_path/'historical.json',full_allowance=True,authorized_cap_usd=70)
    with old.transaction() as state:
        state.update(spent_usd=67.244836605,pending={'unknown':{'usd':.188431}},stopped=True)
    before=old.path.read_bytes()
    path=tmp_path/'new-allowance.json'
    new=CampaignBudget(path,full_allowance=True,authorized_cap_usd=10)
    with new.transaction() as state:state['spent_usd']=9.80
    def reserve(_):
        try:return CampaignBudget(path,full_allowance=True,authorized_cap_usd=10,require_existing=True).reserve(85000,1000)
        except EvaluationLimit:return None
    with ThreadPoolExecutor(max_workers=8) as pool:results=list(pool.map(reserve,range(8)))
    assert sum(value is not None for value in results)==2
    restarted=CampaignBudget(path,full_allowance=True,authorized_cap_usd=10,require_existing=True)
    status=restarted.status()
    assert status['hard_cap_usd']==status['stop_usd']==10
    assert status['spent_usd']+status['held_usd']<=10
    assert status['allowance_scope']=='owner_new_10usd_2026-10-16'
    assert old.path.read_bytes()==before
    # Neither ledger can be silently reinterpreted under the other cap.
    for ledger,cap in ((old.path,10),(new.path,70)):
        with pytest.raises(EvaluationLimit,match='invalid'):
            CampaignBudget(ledger,full_allowance=True,authorized_cap_usd=cap,require_existing=True).status()
    path.unlink()
    with pytest.raises(EvaluationLimit,match='Existing campaign ledger is missing'):
        restarted.reserve(1000,100)
    assert not path.exists()


def test_separate_ten_dollar_allowance_requires_explicit_opt_in_and_scope(tmp_path):
    path=tmp_path/'allowance.json'
    with pytest.raises(ValueError):CampaignBudget(path,authorized_cap_usd=10)
    budget=CampaignBudget(path,full_allowance=True,authorized_cap_usd=10)
    budget.status()
    state=json.loads(path.read_text());state.pop('allowance_scope');path.write_text(json.dumps(state))
    with pytest.raises(EvaluationLimit,match='invalid'):budget.reserve(1000,100)


def test_concurrent_reservations_and_restarts_cannot_cross_the_campaign_stop(tmp_path):
    path=tmp_path/'budget.json';budget=CampaignBudget(path)
    with budget.transaction() as state:state['spent_usd']=37.80
    def reserve(_):
        try:return CampaignBudget(path).reserve(85_000,1000)
        except EvaluationLimit:return None
    with ThreadPoolExecutor(max_workers=8) as pool:results=list(pool.map(reserve,range(8)))
    assert sum(value is not None for value in results)==2
    state=CampaignBudget(path).status()
    assert state['spent_usd']+state['held_usd']<=38<state['hard_cap_usd']


def test_complete_usage_reconciles_once_but_failures_keep_their_hold(tmp_path):
    budget=CampaignBudget(tmp_path/'budget.json')
    identifier=budget.reserve(2000,1000)
    budget.settle(identifier,usage())
    budget.settle(identifier,usage())
    state=budget.status();assert state['spent_usd']==pytest.approx(.0002)
    assert state['held_usd']==0 and len(state['usage'])==1
    budget.reserve(2000,1000)
    assert CampaignBudget(budget.path).status()['held_usd']>0


def test_large_prompt_is_refused_and_an_unreadable_ledger_fails_closed(tmp_path):
    budget=CampaignBudget(tmp_path/'budget.json')
    with pytest.raises(EvaluationLimit):budget.reserve(85001,1000)
    budget.path.write_text('broken')
    with pytest.raises(EvaluationLimit):budget.reserve(1000,1000)


def test_required_ledger_never_bootstraps_or_restarts_a_missing_campaign(tmp_path):
    path = tmp_path / 'missing.json'
    budget = CampaignBudget(path, full_allowance=True, authorized_cap_usd=70, require_existing=True)
    for action in (budget.status, lambda: budget.reserve(1000, 100)):
        with pytest.raises(EvaluationLimit, match='Existing campaign ledger is missing'):
            action()
        assert not path.exists()
    existing = CampaignBudget(path, full_allowance=True, authorized_cap_usd=70)
    with existing.transaction() as state:
        state['spent_usd'] = 67.244836605
        state['pending'] = {'historical': {'usd': .188431}}
        state['usage_violation'] = {'prompt_tokens': 126933}
        state['stopped'] = True
    before = path.read_bytes()
    with pytest.raises(EvaluationLimit, match='admission stop'):
        budget.reserve(1000, 100)
    status = budget.status()
    assert status['spent_usd'] == 67.244836605 and status['held_usd'] == .188431
    assert status['usage_violation'] == {'prompt_tokens': 126933} and status['stopped']
    assert path.read_bytes() == before
    path.unlink()
    with pytest.raises(EvaluationLimit, match='Existing campaign ledger is missing'):
        budget.status()
    assert not path.exists()


@pytest.mark.parametrize('amount', [float('nan'), float('inf'), -1, True, '0'])
def test_invalid_historical_holds_cannot_bypass_admission(tmp_path, amount):
    path = tmp_path / 'budget.json'
    budget = CampaignBudget(path)
    budget.status()
    state = json.loads(path.read_text())
    state['pending'] = {'legacy': {'usd': amount}}
    path.write_text(json.dumps(state))
    before = path.read_bytes()
    with pytest.raises(EvaluationLimit, match='invalid'):
        budget.reserve(1000, 100)
    assert path.read_bytes() == before


def test_provider_guard_covers_create_stream_and_client_options(tmp_path):
    from types import SimpleNamespace
    from agent_runtime.campaign_budget import CampaignProvider,MODEL
    sent=[]
    class Messages:
        def count_tokens(self,**kwargs):return SimpleNamespace(input_tokens=1000)
        def create(self,**kwargs):sent.append(kwargs);return SimpleNamespace(usage=SimpleNamespace(**usage()))
        def stream(self,**kwargs):raise AssertionError('Over-limit stream reached provider')
    class Client:
        messages=Messages()
        def with_options(self,**kwargs):
            assert kwargs.get('max_retries')==0
            return self
    budget=CampaignBudget(tmp_path/'budget.json')
    provider=CampaignProvider(Client(),budget)
    provider.with_options(timeout=5).messages.create(model=MODEL,messages=[],max_tokens=1000)
    assert len(sent)==1 and budget.status()['spent_usd']>0
    with pytest.raises(EvaluationLimit):provider.messages.create(model='another-model',messages=[],max_tokens=1000)
    with budget.transaction() as state:state['spent_usd']=38
    with pytest.raises(EvaluationLimit):provider.messages.stream(model=MODEL,messages=[],max_tokens=1000)
    assert len(sent)==1


def test_missing_usage_keeps_hold_and_actual_prompt_over_limit_stops_the_campaign(tmp_path):
    from agent_runtime.evaluation_budget import observed_usage
    budget=CampaignBudget(tmp_path/'budget.json')
    identifier=budget.reserve(84_000,1000)
    budget.settle(identifier,observed_usage({'output_tokens':200}))
    assert budget.status()['held_usd']>0
    budget.settle(identifier,dict(input_tokens=85_001,output_tokens=200,
                                  cache_creation_input_tokens=0,cache_read_input_tokens=0))
    state=budget.status()
    assert state['stopped'] and state['max_prompt_tokens']==85_001 and state['held_usd']>0
    with pytest.raises(EvaluationLimit):budget.reserve(1000,1000)


def test_sonnet_uses_shared_cap_own_rates_and_preserves_legacy_timeout_hold(tmp_path):
    from agent_runtime.campaign_budget import SONNET_MODEL
    budget=CampaignBudget(tmp_path/'budget.json')
    old=budget.reserve(2000,1000)
    old_hold=budget.status()['pending'][old]
    sonnet=budget.reserve(2000,1000,model=SONNET_MODEL)
    assert budget.status()['pending'][sonnet]['usd']==pytest.approx(old_hold['usd']*20)
    budget.settle(sonnet,usage())
    state=budget.status()
    assert state['spent_usd']==pytest.approx(.004)
    assert state['usage'][-1]['model']==SONNET_MODEL
    assert state['pending'][old]==old_hold
    assert state['held_usd']==old_hold['usd']
    with budget.transaction() as state:state['spent_usd']=37.9
    with pytest.raises(EvaluationLimit):budget.reserve(85000,1000,model=SONNET_MODEL)
    with pytest.raises(EvaluationLimit):budget.reserve(1000,100,model='unknown')


def test_selected_sonnet_provider_cannot_silently_send_haiku_or_change_on_options(tmp_path):
    from types import SimpleNamespace
    from agent_runtime.campaign_budget import CampaignProvider,SONNET_MODEL,MODEL
    sent=[]
    class Messages:
        def count_tokens(self,**kwargs):return SimpleNamespace(input_tokens=1000)
        def create(self,**kwargs):sent.append(kwargs);return SimpleNamespace(usage=SimpleNamespace(**usage()))
    class Client:
        messages=Messages()
        def with_options(self,**kwargs):return self
    provider=CampaignProvider(Client(),CampaignBudget(tmp_path/'budget.json'),SONNET_MODEL).with_options(timeout=5)
    with pytest.raises(EvaluationLimit):provider.messages.create(model=MODEL,messages=[],max_tokens=1000)
    provider.messages.create(model=SONNET_MODEL,messages=[],max_tokens=1000)
    assert len(sent)==1 and sent[0]['model']==SONNET_MODEL


def test_later_safe_settlement_cannot_clear_an_existing_usage_stop(tmp_path):
    budget=CampaignBudget(tmp_path/'budget.json')
    bad=budget.reserve(1000,100)
    safe=budget.reserve(1000,1000)
    budget.settle(bad,usage())
    assert budget.status()['stopped']
    budget.settle(safe,usage())
    assert budget.status()['stopped']
    assert bad in budget.status()['pending']


def test_explicit_full_allowance_migration_preserves_unknown_holds_and_audit(tmp_path):
    old=CampaignBudget(tmp_path/'ledger.json');identifier=old.reserve(1000,1000)
    before=old.status()
    full=CampaignBudget(old.path,full_allowance=True);state=full.status()
    assert state['stop_usd']==state['hard_cap_usd']==40
    assert state['pending']==before['pending'] and identifier in state['pending']
    assert state['calls']==before['calls'] and state['usage']==before['usage']
    assert state['spend_authorizations'][0]['from_stop_usd']==38
    assert state['spend_authorizations'][0]['to_stop_usd']==40
    assert len(full.status()['spend_authorizations'])==1
    with pytest.raises(EvaluationLimit):CampaignBudget(old.path).reserve(1000,1000)


def test_full_allowance_concurrent_reservations_still_cannot_cross_hard_cap(tmp_path):
    path=tmp_path/'ledger.json';budget=CampaignBudget(path,full_allowance=True)
    with budget.transaction() as state:state['spent_usd']=39.8
    def reserve(_):
        try:return CampaignBudget(path,full_allowance=True).reserve(85000,1000)
        except EvaluationLimit:return None
    with ThreadPoolExecutor(max_workers=8) as pool:results=list(pool.map(reserve,range(8)))
    assert sum(x is not None for x in results)==2
    state=budget.status();assert state['spent_usd']+state['held_usd']<=40
    with pytest.raises(EvaluationLimit):budget.reserve_advisor(1000,6000,'claude-opus-5-5',4096)


def test_full_allowance_does_not_clear_existing_stop_or_accept_a_larger_cap(tmp_path):
    budget=CampaignBudget(tmp_path/'ledger.json')
    with budget.transaction() as state:state['stopped']=True
    full=CampaignBudget(budget.path,full_allowance=True)
    with pytest.raises(EvaluationLimit):full.reserve(1000,1000)
    assert full.status()['stopped']
    with full.transaction() as state:state['hard_cap_usd']=41
    with pytest.raises(EvaluationLimit):full.reserve(1000,1000)


def test_owner_twenty_dollar_extension_preserves_entire_prior_ledger(tmp_path):
    old=CampaignBudget(tmp_path/'ledger.json',full_allowance=True)
    unknown=old.reserve(1000,1000)
    settled=old.reserve(1000,1000);old.settle(settled,usage())
    before=old.status()
    extended=CampaignBudget(old.path,full_allowance=True,authorized_cap_usd=60)
    after=extended.status()
    assert after['hard_cap_usd']==after['stop_usd']==60
    for key in ('spent_usd','calls','usage','pending','stopped','max_prompt_tokens'):
        assert after[key]==before[key]
    assert unknown in after['pending']
    auth=after['spend_authorizations'][-1]
    assert auth['from_hard_cap_usd']==40 and auth['hard_cap_usd']==60
    assert auth['from_stop_usd']==40 and auth['to_stop_usd']==60
    assert extended.status()['spend_authorizations']==after['spend_authorizations']
    with pytest.raises(EvaluationLimit):old.reserve(1000,1000)


@pytest.mark.parametrize('cap',[True,41,59,61,80,float('inf'),float('nan'),'60'])
def test_unapproved_campaign_caps_cannot_be_selected(tmp_path,cap):
    with pytest.raises(ValueError):CampaignBudget(tmp_path/'ledger.json',full_allowance=True,authorized_cap_usd=cap)


def test_extension_needs_explicit_full_allowance_and_preserves_stop(tmp_path):
    path=tmp_path/'ledger.json'
    with pytest.raises(ValueError):CampaignBudget(path,authorized_cap_usd=60)
    old=CampaignBudget(path,full_allowance=True)
    with old.transaction() as state:state['stopped']=True
    extended=CampaignBudget(path,full_allowance=True,authorized_cap_usd=60)
    with pytest.raises(EvaluationLimit):extended.reserve(1000,1000)
    assert extended.status()['stopped'] is True


def test_extended_concurrent_holds_never_cross_sixty_dollars(tmp_path):
    path=tmp_path/'ledger.json';budget=CampaignBudget(path,full_allowance=True,authorized_cap_usd=60)
    with budget.transaction() as state:state['spent_usd']=59.8
    def reserve(_):
        try:return CampaignBudget(path,full_allowance=True,authorized_cap_usd=60).reserve(85000,1000)
        except EvaluationLimit:return None
    with ThreadPoolExecutor(max_workers=8) as pool:results=list(pool.map(reserve,range(8)))
    assert sum(x is not None for x in results)==2
    state=budget.status();assert state['spent_usd']+state['held_usd']<=60
    with pytest.raises(EvaluationLimit):budget.reserve_advisor(1000,6000,'claude-opus-5-5',4096)


def test_explicit_cache_ttls_settle_at_reported_rates_but_reservations_stay_worst_case(tmp_path):
    budget=CampaignBudget(tmp_path/'ledger.json')
    identifier=budget.reserve(3000,1000);held=budget.status()['held_usd']
    u=usage();u['cache_creation_input_tokens']=1000
    u['cache_creation']={'ephemeral_5m_input_tokens':900,'ephemeral_1h_input_tokens':100}
    budget.settle(identifier,u);s=budget.status()
    assert held>.0004
    assert s['spent_usd']==pytest.approx(.0003325)
    assert s['usage'][0]['cache_creation_1h_input_tokens']==100


@pytest.mark.parametrize('split',[{'ephemeral_5m_input_tokens':900,'ephemeral_1h_input_tokens':0},
    {'ephemeral_5m_input_tokens':1000,'ephemeral_1h_input_tokens':True},
    {'ephemeral_1h_input_tokens':0}])
def test_bad_explicit_cache_split_keeps_complete_reservation_and_stops(tmp_path,split):
    b=CampaignBudget(tmp_path/'ledger.json');identifier=b.reserve(3000,1000)
    u=usage();u['cache_creation_input_tokens']=1000;u['cache_creation']=split
    b.settle(identifier,u);s=b.status()
    assert identifier in s['pending'] and s['stopped'] and s['spent_usd']==0


def test_campaign_stream_preserves_real_sdk_cache_ttl_evidence(tmp_path):
    from types import SimpleNamespace as NS
    from anthropic.types import Usage
    from agent_runtime.campaign_budget import CampaignProvider,MODEL
    final=NS(usage=Usage(input_tokens=1000,output_tokens=200,cache_creation_input_tokens=1000,
        cache_read_input_tokens=0,cache_creation={'ephemeral_5m_input_tokens':900,'ephemeral_1h_input_tokens':100}))
    class Manager:
        def __enter__(self):return self
        def __exit__(self,*args):return False
        def get_final_message(self):return final
    class Messages:
        def count_tokens(self,**kwargs):return NS(input_tokens=3000)
        def stream(self,**kwargs):return Manager()
    class Client:
        messages=Messages()
        def with_options(self,**kwargs):return self
    b=CampaignBudget(tmp_path/'ledger.json');p=CampaignProvider(Client(),b)
    with p.messages.stream(model=MODEL,messages=[],max_tokens=1000)as stream:
        assert stream.get_final_message() is final
        assert stream.get_final_message() is final
    state=b.status()
    assert state['spent_usd']==pytest.approx(.0003325)
    assert len(state['usage'])==1 and not state['pending']


def test_owner_seventy_cap_extension_preserves_existing_holds_and_stop(tmp_path):
    path=tmp_path/'ledger.json'
    old=CampaignBudget(path,full_allowance=True,authorized_cap_usd=60)
    hold=old.reserve(1000,100)
    with old.transaction() as state:
        state['stopped']=True
        state['usage_violation']={'original':'preserved'}
    before=json.loads(path.read_text())
    extended=CampaignBudget(path,full_allowance=True,authorized_cap_usd=70)
    after=extended.status()
    current=json.loads(path.read_text())
    assert current['hard_cap_usd']==70 and current['stop_usd']==70
    assert current['pending']==before['pending'] and current['spent_usd']==before['spent_usd']
    assert current['stopped'] and current['usage_violation']==before['usage_violation']
    assert 'another10USD' in current['spend_authorizations'][-1]['reason']
    with pytest.raises(EvaluationLimit):extended.reserve(1000,100)
