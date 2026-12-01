"""Explicit local reconciliation of provider-reported cache TTLs, never unknown calls."""
from collections import Counter, defaultdict
from datetime import datetime, timezone
import hashlib
import json
from pathlib import Path

from .campaign_budget import MODEL, RATES, _reported_cache_1h, _usage_price
from .evaluation_budget import EvaluationLimit

FIELDS=('input_tokens','output_tokens','cache_creation_input_tokens','cache_read_input_tokens')


def _key(row,model=None):
    return (row.get('model') or model or MODEL,*(row.get(k,0) for k in FIELDS))


def reconcile(budget,log_path,*,expected_ledger_sha256,expected_log_sha256):
    """Match complete token/model multisets; keep ambiguous or missing evidence conservative.

    Call only after stopping paid runners. Hash preconditions also reject a
    changed ledger/log snapshot. Pending reservations and stop flags are untouched.
    """
    raw=Path(log_path).read_bytes()
    if hashlib.sha256(raw).hexdigest()!=expected_log_sha256:
        raise EvaluationLimit('Usage evidence changed; no reconciliation applied')
    try:
        logged=defaultdict(list)
        for line in raw.splitlines():
            record=json.loads(line);usage=record.get('usage') or {}
            for row in usage.get('iterations') or [usage]:
                if any(type(row.get(k)) is not int or row[k]<0 for k in FIELDS):continue
                key=_key(row,record.get('model'))
                if key[0] not in RATES or not row['cache_creation_input_tokens']:continue
                logged[key].append(_reported_cache_1h(row))
    except (ValueError,TypeError,KeyError) as error:
        raise EvaluationLimit('Invalid usage evidence; no reconciliation applied') from error
    with budget.transaction() as state:
        if hashlib.sha256(budget.path.read_bytes()).hexdigest()!=expected_ledger_sha256:
            raise EvaluationLimit('Campaign ledger changed; no reconciliation applied')
        if hashlib.sha256(Path(log_path).read_bytes()).hexdigest()!=expected_log_sha256:
            raise EvaluationLimit('Usage evidence changed; no reconciliation applied')
        before=state['spent_usd'];before_stop=state['stopped'];pending=json.dumps(state['pending'],sort_keys=True)
        if abs(sum(row['estimated_usd'] for row in state['usage'])-before)>1e-8:
            raise EvaluationLimit('Settled usage does not reconcile to spend; no change applied')
        groups=defaultdict(list)
        for row in state['usage']:
            if row.get('cache_creation_input_tokens'):groups[_key(row)].append(row)
        changed=0;reduction=0.;unmatched=0
        for key,rows in groups.items():
            evidence=logged.get(key,[])
            if len(evidence)!=len(rows) or any(one is None for one in evidence):
                unmatched+=sum(_reported_cache_1h(row) is None for row in rows);continue
            available=Counter(evidence)
            known=[_reported_cache_1h(row) for row in rows if _reported_cache_1h(row) is not None]
            known_counts=Counter(known)
            if known_counts-available:
                unmatched+=sum(_reported_cache_1h(row) is None for row in rows);continue
            available.subtract(known_counts)
            # Only aggregate equivalence is claimed when identical token tuples
            # occur more than once. Their complete TTL multiset fixes total cost.
            remaining=iter(available.elements())
            for row in rows:
                if _reported_cache_1h(row) is not None:continue
                prior=row['estimated_usd']
                if abs(prior-_usage_price(key[0],row))>1e-10:
                    raise EvaluationLimit('Old usage rate differs; no reconciliation applied')
                one=next(remaining)
                priced={**row,'cache_creation_1h_input_tokens':one}
                cost=_usage_price(key[0],priced)
                if cost>prior+1e-12:raise EvaluationLimit('Reconciliation would increase a settled cost')
                row.update(cache_creation_1h_input_tokens=one,
                           cache_creation_5m_input_tokens=row['cache_creation_input_tokens']-one,
                           estimated_usd_before_reported_ttl=prior,estimated_usd=cost)
                reduction+=prior-cost;changed+=1
        state['spent_usd']=before-reduction
        assert json.dumps(state['pending'],sort_keys=True)==pending
        report={'kind':'provider_reported_cache_ttl','log_sha256':expected_log_sha256,
                'ledger_before_sha256':expected_ledger_sha256,'entries_reconciled':changed,
                'entries_left_conservative':unmatched,'before_usd':before,
                'after_usd':state['spent_usd'],'reduction_usd':reduction,
                'pending_reservations_unchanged':True,'stop_flag_unchanged':state['stopped']==before_stop,'stopped_after':state['stopped'],
                'hard_cap_usd':state['hard_cap_usd'],'admission_stop_usd':state['stop_usd']}
        if changed:
            state.setdefault('cache_ttl_reconciliations',[]).append({
                **report,'at':datetime.now(timezone.utc).isoformat()})
        return report
