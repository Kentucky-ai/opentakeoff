import hashlib
import json

import pytest

from agent_runtime.campaign_budget import CampaignBudget,MODEL
from agent_runtime.campaign_cache_reconcile import reconcile
from agent_runtime.evaluation_budget import EvaluationLimit


def sha(path):return hashlib.sha256(path.read_bytes()).hexdigest()


def sample():
    return dict(input_tokens=1000,output_tokens=200,cache_creation_input_tokens=1000,cache_read_input_tokens=0)


def setup(tmp_path,*,records=1):
    b=CampaignBudget(tmp_path/'ledger.json');rows=[]
    for _ in range(records):
        ident=b.reserve(3000,1000);u=sample();b.settle(ident,u)
        rows.append({'model':MODEL,'usage':{**u,'cache_creation_1h_input_tokens':0}})
    hold=b.reserve(1000,1000)
    log=tmp_path/'usage.jsonl';log.write_text(''.join(json.dumps(r)+'\n'for r in rows))
    return b,log,hold


def apply(b,log):return reconcile(b,log,expected_ledger_sha256=sha(b.path),expected_log_sha256=sha(log))


def test_provider_ttl_reconciliation_preserves_unknown_holds_and_is_idempotent(tmp_path):
    b,log,hold=setup(tmp_path);before=b.status();r=apply(b,log);after=b.status()
    assert r['entries_reconciled']==1
    assert r['stop_flag_unchanged'] is True and r['stopped_after'] is False
    assert r['before_usd']==pytest.approx(.0004)
    assert r['after_usd']==pytest.approx(.000325)
    assert after['pending']==before['pending'] and hold in after['pending']
    assert after['calls']==before['calls'] and after['stopped']==before['stopped']
    assert after['hard_cap_usd']==40 and after['stop_usd']==38
    assert after['usage'][0]['cache_creation_5m_input_tokens']==1000
    assert len(after['cache_ttl_reconciliations'])==1
    assert apply(b,log)['entries_reconciled']==0
    assert b.status()['spent_usd']==after['spent_usd']
    assert len(b.status()['cache_ttl_reconciliations'])==1


@pytest.mark.parametrize('fault',['missing','duplicate','missing_ttl','wrong_model'])
def test_ambiguous_or_missing_evidence_stays_conservative(tmp_path,fault):
    b,log,_=setup(tmp_path);rows=[json.loads(l)for l in log.read_text().splitlines()]
    if fault=='missing':rows=[]
    if fault=='duplicate':rows*=2
    if fault=='missing_ttl':rows[0]['usage'].pop('cache_creation_1h_input_tokens')
    if fault=='wrong_model':rows[0]['model']='claude-sonnet-5-5'
    log.write_text(''.join(json.dumps(r)+'\n'for r in rows));before=b.status()
    assert apply(b,log)['entries_reconciled']==0
    assert b.status()['spent_usd']==before['spent_usd']
    assert b.status()['pending']==before['pending']


@pytest.mark.parametrize('field',['ledger','log'])
def test_changed_snapshot_precondition_cannot_apply_partial_reconciliation(tmp_path,field):
    b,log,_=setup(tmp_path);ledger_hash,log_hash=sha(b.path),sha(log)
    if field=='ledger':b.reserve(1000,1000)
    else:log.write_text(log.read_text()+'{}\n')
    before=b.path.read_bytes()
    with pytest.raises(EvaluationLimit):reconcile(b,log,expected_ledger_sha256=ledger_hash,expected_log_sha256=log_hash)
    assert b.path.read_bytes()==before


def test_duplicate_token_tuples_require_complete_ttl_multiset_and_keep_known_entries(tmp_path):
    b,log,_=setup(tmp_path,records=2);rows=[json.loads(l)for l in log.read_text().splitlines()]
    rows[1]['usage']['cache_creation_1h_input_tokens']=1000
    log.write_text(''.join(json.dumps(r)+'\n'for r in rows))
    r=apply(b,log)
    assert r['entries_reconciled']==2
    assert r['after_usd']==pytest.approx(.000725)
    assert sorted(x['cache_creation_1h_input_tokens']for x in b.status()['usage'])==[0,1000]
    assert apply(b,log)['entries_reconciled']==0


@pytest.mark.parametrize('bad',[-1,1001,True,'0'])
def test_invalid_provider_ttl_cannot_release_money(tmp_path,bad):
    b,log,_=setup(tmp_path);r=json.loads(log.read_text());r['usage']['cache_creation_1h_input_tokens']=bad
    log.write_text(json.dumps(r)+'\n');before=b.path.read_bytes()
    with pytest.raises(EvaluationLimit):apply(b,log)
    assert b.path.read_bytes()==before


def test_reconciliation_never_clears_a_stop_flag(tmp_path):
    b,log,_=setup(tmp_path)
    with b.transaction()as state:state['stopped']=True
    apply(b,log)
    assert b.status()['stopped']
    with pytest.raises(EvaluationLimit):b.reserve(1,1)
