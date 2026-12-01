"""Durable pre-call reservations for the owner's authorized campaign.

The harness defaults to a $38 admission stop. An explicit owner-authorized
full-allowance option admits up to $40 including outstanding calls and errors.
The owner explicitly extended the campaign to60USD on October16. That extension
requires a separate cap opt-in; the default40USD ceiling remains unchanged.
It cannot change the API account's billing limit. It controls only this campaign.
The separately authorized10USD allowance starts from zero in its own scoped
ledger; it cannot reinterpret or reset an existing40/60/70USD campaign ledger.
"""
from contextlib import contextmanager
import durable
from platform_compat import fcntl
import json
import math
import os
from pathlib import Path
import secrets
import tempfile
from .evaluation_budget import EvaluationLimit

MODEL='claude-haiku-5-5'
SONNET_MODEL='claude-sonnet-5-5'
OPUS_MODEL='claude-opus-5-5'
# Sonnet comparison explicitly authorized by the owner. Published API pricing:
# https://claude.com/pricing (checked 2026-10-15). Cache writes use the more
# conservative 1-hour rate, matching the existing Haiku ledger convention.
RATES={MODEL:(.10,.50,.20,.01), SONNET_MODEL:(2.,10.,4.,.10), OPUS_MODEL:(4.,20.,8.,.20)}
HARD_CAP_USD=40.
STOP_USD=38.
MAX_PROMPT_TOKENS=85_000
NEW_ALLOWANCE_SCOPE='owner_new_10usd_2026-10-16'


def _reported_cache_1h(usage):
    """Only explicit provider TTL evidence can lower a settled cache-write cost."""
    total=usage['cache_creation_input_tokens']
    flat=usage.get('cache_creation_1h_input_tokens')
    nested=usage.get('cache_creation')
    if nested is not None:
        if not isinstance(nested,dict):raise ValueError('Invalid cache TTL usage')
        five=nested.get('ephemeral_5m_input_tokens');one=nested.get('ephemeral_1h_input_tokens')
        if any(type(n) is not int or n<0 for n in (five,one)) or five+one!=total:
            raise ValueError('Inconsistent cache TTL usage')
        if flat is not None and (type(flat) is not int or flat!=one):
            raise ValueError('Conflicting cache TTL usage')
        return one
    if flat is not None:
        if type(flat) is not int or not 0<=flat<=total:raise ValueError('Invalid reported cache TTL usage')
        return flat
    return None


def _usage_price(model,usage):
    inp,out,write,read=RATES[model]
    one=_reported_cache_1h(usage)
    one=usage['cache_creation_input_tokens'] if one is None else one
    five=usage['cache_creation_input_tokens']-one
    return (usage['input_tokens']*inp+usage['output_tokens']*out+
            one*write+five*inp*1.25+usage['cache_read_input_tokens']*read)/1e6


class CampaignBudget:
    def __init__(self,path,*,full_allowance=False,authorized_cap_usd=HARD_CAP_USD,require_existing=False):
        if type(require_existing) is not bool:raise ValueError('require_existing must be explicit boolean')
        self.require_existing=require_existing
        if type(full_allowance) is not bool:raise ValueError('full_allowance must be explicit boolean')
        if type(authorized_cap_usd) not in (int,float) or authorized_cap_usd not in (10.,HARD_CAP_USD,60.,70.):
            raise ValueError('Only the separate10USD allowance or existing40/60/70USD caps are supported')
        if authorized_cap_usd!=HARD_CAP_USD and not full_allowance:
            raise ValueError('The extended cap requires explicit full_allowance')
        self.hard_cap_usd=float(authorized_cap_usd)
        self.stop_usd=self.hard_cap_usd if full_allowance else STOP_USD
        self.path=Path(path);self.path.parent.mkdir(parents=True,exist_ok=True)

    @contextmanager
    def transaction(self):
        lock=os.open(str(self.path)+'.lock',os.O_CREAT|os.O_RDWR,0o600)
        with os.fdopen(lock,'w') as stream:
            fcntl.flock(stream,fcntl.LOCK_EX)
            try:
                if self.require_existing and not self.path.is_file():
                    raise EvaluationLimit('Existing campaign ledger is missing; reconcile prior spend and holds before paid calls')
                separate=self.hard_cap_usd==10.
                initial_cap=10. if separate else HARD_CAP_USD
                state=json.loads(self.path.read_text()) if self.path.exists() else {
                    'version':1,'model':MODEL,'hard_cap_usd':initial_cap,'stop_usd':min(self.stop_usd,initial_cap),
                    **({'allowance_scope':NEW_ALLOWANCE_SCOPE} if separate else {}),
                    'spent_usd':0.,'pending':{},'calls':0,'max_prompt_tokens':0,'stopped':False,'usage':[]}
                allowed_caps={10.} if separate else {cap for cap in (HARD_CAP_USD,60.,70.) if cap<=self.hard_cap_usd}
                allowed_stops={STOP_USD,*allowed_caps} if self.stop_usd!=STOP_USD else {STOP_USD}
                if (state['version']!=1 or state['model']!=MODEL or type(state['hard_cap_usd']) not in (int,float)
                    or state['hard_cap_usd'] not in allowed_caps or state['hard_cap_usd']>self.hard_cap_usd
                    or state['stop_usd'] not in allowed_stops or state['stop_usd']>state['hard_cap_usd']
                    or (separate and state.get('allowance_scope')!=NEW_ALLOWANCE_SCOPE)
                    or not math.isfinite(state['spent_usd'])
                    or state['spent_usd']<0 or not isinstance(state['pending'],dict)
                    or any(not isinstance(row,dict) or type(row.get('usd')) not in (int,float)
                           or not math.isfinite(row['usd']) or row['usd']<0 for row in state['pending'].values())):
                    raise ValueError('invalid campaign ledger')
            except (ValueError,KeyError,TypeError,OSError) as error:
                raise EvaluationLimit('Campaign ledger is invalid; no paid request sent') from error
            if state['stop_usd'] != self.stop_usd or state['hard_cap_usd']!=self.hard_cap_usd:
                # Explicit opt-in only. Preserve every usage/unknown-error hold
                # and stop flag; this never resumes a usage-violation stop.
                from datetime import datetime, timezone
                state.setdefault('spend_authorizations',[]).append({
                    'at':datetime.now(timezone.utc).isoformat(),
                    'from_stop_usd':state['stop_usd'],'to_stop_usd':self.stop_usd,
                    'from_hard_cap_usd':state['hard_cap_usd'],'hard_cap_usd':self.hard_cap_usd,
                    'reason':('Owner explicitly authorized another10USD, total70USD, for source-to-agent reliability on2026-10-16' if self.hard_cap_usd==70 else 'Owner explicitly authorized an additional20USD, total60USD, on2026-10-16'
                              if self.hard_cap_usd==60 else 'Owner explicitly requested the full40USD campaign allowance')})
                state['stop_usd']=self.stop_usd
                state['hard_cap_usd']=self.hard_cap_usd
            yield state
            fd,temporary=tempfile.mkstemp(prefix='campaign-budget-',dir=self.path.parent)
            try:
                with os.fdopen(fd,'w') as output:
                    json.dump(state,output,allow_nan=False);output.flush();os.fsync(output.fileno())
                durable.replace(temporary,self.path)
            finally:Path(temporary).unlink(missing_ok=True)

    def reserve(self,input_tokens,output_tokens,*,model=MODEL):
        if model not in RATES:
            raise EvaluationLimit('Model is not authorized for this campaign; no paid request sent')
        if (type(input_tokens) is not int or not 0<=input_tokens<=MAX_PROMPT_TOKENS
            or type(output_tokens) is not int or not 0<output_tokens<=128_000):
            raise EvaluationLimit('Campaign prompt/output budget exceeded; no paid request sent')
        # Covers 1-hour cache writes and 5x long-context rates even though the
        # prompt guard forbids the long-context tier. Errors retain this hold.
        factor={MODEL:1,SONNET_MODEL:20,OPUS_MODEL:40}[model]
        ceiling=((math.ceil(input_tokens*1.1)+128)*1.0+output_tokens*2.5)*factor/1_000_000
        with self.transaction() as state:
            held=sum(row['usd'] for row in state['pending'].values())
            if state['stopped'] or state['spent_usd']+held+ceiling>state['stop_usd']:
                raise EvaluationLimit('Campaign admission stop reached; no paid request sent')
            identifier=secrets.token_hex(16)
            state['pending'][identifier]={'usd':ceiling,'input_tokens':input_tokens,'output_tokens':output_tokens}
            if model!=MODEL:state['pending'][identifier]['model']=model
            state['calls']+=1
            state['max_prompt_tokens']=max(state['max_prompt_tokens'],input_tokens)
        return identifier

    def settle(self,identifier,usage):
        required=('input_tokens','output_tokens','cache_creation_input_tokens','cache_read_input_tokens')
        if any(type(usage.get(key)) is not int or usage[key]<0 for key in required):return
        prompt=sum(usage[key] for key in ('input_tokens','cache_creation_input_tokens','cache_read_input_tokens'))
        # Default to the 1-hour write rate when the provider omits TTL details.
        # Explicit complete TTL usage settles at its reported rate.
        with self.transaction() as state:
            reservation=state['pending'].get(identifier)
            if reservation is None:return
            if reservation.get('kind')=='native_advisor':
                state['stopped']=True
                return # Advisor sub-inferences must never be priced as Haiku.
            model=reservation.get('model',MODEL)
            if model not in RATES:
                state['stopped']=True
                return
            try:
                cost=_usage_price(model,usage)
                one=_reported_cache_1h(usage)
            except ValueError:
                state['stopped']=True;state['cache_usage_violation']=True
                return # Retain the complete reservation on inconsistent TTL data.
            cost*=5 if prompt>100_000 else 1
            state['max_prompt_tokens']=max(state['max_prompt_tokens'],prompt)
            if prompt>MAX_PROMPT_TOKENS or prompt>math.ceil(reservation['input_tokens']*1.1)+128 or usage['output_tokens']>reservation['output_tokens'] or cost>reservation['usd']:
                state['stopped']=True
                state['usage_violation']={'prompt_tokens':prompt,'output_tokens':usage['output_tokens']}
                return # Keep the complete hold; this response is not safe to reconcile.
            del state['pending'][identifier]
            state['spent_usd']+=cost
            state['max_prompt_tokens']=max(state['max_prompt_tokens'],prompt)
            state['usage'].append({**usage,**({'cache_creation_1h_input_tokens':one} if one is not None else {}),'estimated_usd':cost,**({'model':model} if model!=MODEL else {})})
            state['stopped']=state['stopped'] or state['spent_usd']>=state['stop_usd']

    def reserve_advisor(self,counted,output_tokens,advisor_model,advisor_output=2048,advisor_uses=1):
        if (advisor_model not in (SONNET_MODEL,OPUS_MODEL) or type(counted) is not int
                or not 0<=counted<=MAX_PROMPT_TOKENS or type(output_tokens) is not int
                or type(advisor_uses) is not int or not 0<=advisor_uses<=4
                or not 1<=output_tokens<=16000 or type(advisor_output) is not int or not 1024<=advisor_output<=4096):
            raise EvaluationLimit('Native advisor request exceeds campaign limits')
        # Reserve the full declared server-tool limit even though the stream
        # monitor permits only one consultation per request. Disconnecting
        # a stream is not proof a server-side sub-inference was never billed.
        # Counting returns only the first executor prompt, not later iterations.
        factor=20 if advisor_model==SONNET_MODEL else 40
        ceiling=((advisor_uses+1)*((math.ceil(MAX_PROMPT_TOKENS*1.1)+128)+output_tokens*2.5)
                 +advisor_uses*factor*((math.ceil(MAX_PROMPT_TOKENS*1.1)+128)+advisor_output*2.5))/1e6
        with self.transaction() as state:
            if state['stopped'] or state['spent_usd']+sum(v['usd'] for v in state['pending'].values())+ceiling>state['stop_usd']:
                raise EvaluationLimit('Campaign stop threshold reached; no native advisor request sent')
            identifier=secrets.token_hex(16)
            state['pending'][identifier]={'kind':'native_advisor','usd':ceiling,'input_tokens':MAX_PROMPT_TOKENS,
                'output_tokens':output_tokens,'advisor_model':advisor_model,'advisor_output':advisor_output,'advisor_uses':advisor_uses}
            state['calls']+=1;state['max_prompt_tokens']=max(state['max_prompt_tokens'],counted)
        return identifier

    def settle_advisor(self,identifier,usage):
        fields=('input_tokens','output_tokens','cache_creation_input_tokens','cache_read_input_tokens')
        with self.transaction() as state:
            reservation=state['pending'].get(identifier)
            if not reservation:return
            rows=usage.get('iterations')
            valid=isinstance(rows,list) and bool(rows)
            messages=[];advisors=[];priced=[]
            if valid:
                for row in rows:
                    if not isinstance(row,dict) or any(type(row.get(k)) is not int or row[k]<0 for k in fields):valid=False;break
                    kind=row.get('type');model=MODEL if kind=='message' else row.get('model')
                    if kind not in ('message','advisor_message') or model not in RATES:valid=False;break
                    if kind=='message' and row.get('model') not in (None,MODEL):valid=False;break
                    if kind=='advisor_message' and model!=reservation['advisor_model']:valid=False;break
                    prompt=sum(row[k] for k in (fields[0],fields[2],fields[3]))
                    cap=reservation['output_tokens'] if kind=='message' else reservation['advisor_output']
                    if prompt>MAX_PROMPT_TOKENS or row['output_tokens']>cap:valid=False;break
                    (messages if kind=='message' else advisors).append(row)
                    try:
                        cost=_usage_price(model,row);one=_reported_cache_1h(row)
                    except ValueError:valid=False;break
                    priced.append({**{k:row[k] for k in fields},
                        **({'cache_creation_1h_input_tokens':one} if one is not None else {}),
                        'model':model,'iteration_type':kind,'origin':'native_advisor','estimated_usd':cost})
            valid=valid and 1<=len(messages)<=reservation.get('advisor_uses',1)+1 and len(advisors)<=reservation.get('advisor_uses',1) and all(
                type(usage.get(k)) is int and sum(row[k] for row in messages)==usage[k] for k in fields)
            total=sum(row['estimated_usd'] for row in priced)
            if not valid or total>reservation['usd']:
                state['stopped']=True
                state['native_advisor_usage_violation']=True
                return # Preserve the entire hold for reconciliation.
            del state['pending'][identifier]
            state['spent_usd']+=total;state['usage'].extend(priced)
            state['max_prompt_tokens']=max(state['max_prompt_tokens'],*(
                sum(row[k] for k in (fields[0],fields[2],fields[3])) for row in rows))
            state['stopped']=state['stopped'] or state['spent_usd']>=state['stop_usd']

    def status(self):
        with self.transaction() as state:
            return {**state,'held_usd':sum(row['usd'] for row in state['pending'].values())}


from .evaluation_budget import BudgetedMessages,BudgetedProvider,observed_usage


class CampaignMessages(BudgetedMessages):
    def __init__(self,messages,budget,model=MODEL,effort=None):
        super().__init__(messages,budget)
        self.model=model
        self.effort=effort

    def _observed_usage(self,usage):
        row=observed_usage(usage)
        raw=usage.model_dump(mode='json') if hasattr(usage,'model_dump') else usage if isinstance(usage,dict) else {}
        for key in ('cache_creation','cache_creation_1h_input_tokens'):
            if raw.get(key) is not None:row[key]=raw[key]
        return row

    def _reserve(self,kwargs):
        if any(str(tool.get('type','')).startswith('tool_search_tool_') for tool in kwargs.get('tools',[])):
            raise EvaluationLimit('Native tool-search execution usage is not bounded by this campaign counter; no paid request sent')
        if kwargs.get('model')!=self.model:
            raise EvaluationLimit('Request differs from the selected campaign model; no paid request sent')
        if self.effort:kwargs['output_config']={**kwargs.get('output_config',{}),'effort':self.effort}
        counted=self.original.count_tokens(**{k:kwargs[k] for k in ('model','messages','system','tools') if k in kwargs})
        return self.budget.reserve(counted.input_tokens,kwargs['max_tokens'],model=self.model)

    def create(self,**kwargs):
        reservation=self._reserve(kwargs)
        result=self.original.create(**kwargs)
        usage=getattr(result,'usage',None)
        if usage is not None:
            row=self._observed_usage(usage)
            self.budget.settle(reservation,row);self.usage.append(row)
        return result

    def count_tokens(self,**kwargs):
        return self.original.count_tokens(**kwargs)


class CampaignProvider(BudgetedProvider):
    model=MODEL
    requires_counted_context=True
    def __init__(self,client,budget,model=MODEL,effort=None):
        if model not in RATES:raise EvaluationLimit('Unauthorized campaign model')
        self.model=model
        if effort not in (None,'low','medium','high'):raise EvaluationLimit('Unsupported campaign effort')
        self.effort=effort
        self.client=client.with_options(max_retries=0);self.budget=budget
        self.messages=CampaignMessages(self.client.messages,budget,model,effort)

    def with_options(self,**kwargs):
        kwargs['max_retries']=0
        return CampaignProvider(self.client.with_options(**kwargs),self.budget,self.model,self.effort)
