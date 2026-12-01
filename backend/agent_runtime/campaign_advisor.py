"""Opt-in native Anthropic advisor experiment; never the product default.

Bounded consultations per agent run, exact iteration billing, and a stream
monitor that permits only one consultation per reserved provider request.
"""
import threading
import logging

from .campaign_budget import MODEL, SONNET_MODEL, OPUS_MODEL
from .evaluation_budget import EvaluationLimit

BETA='advisor-tool-2026-03-01'


class AdvisorState:
    def __init__(self,max_consultations=1):
        self.max_consultations=max_consultations
        self.lock=threading.Lock()
        self.calls={}

    def used(self,run):
        with self.lock:return len(self.calls.get(run,()))>=self.max_consultations

    def observe(self,run,identifier):
        with self.lock:
            ids=self.calls.setdefault(run,set())
            if identifier not in ids and len(ids)>=self.max_consultations:
                raise EvaluationLimit('Native advisor consultation cap reached; stream stopped before another consultation')
            ids.add(identifier)


class AdvisorMessages:
    def __init__(self,client,budget,advisor,state,effort,cache_ttl,advisor_output):
        self.original=client.beta.messages
        self.budget=budget;self.advisor=advisor;self.state=state
        self.effort=effort
        self.cache_ttl=cache_ttl
        self.advisor_output=advisor_output

    def _run(self):
        from .runs import current_id
        run=current_id()
        if not run:raise EvaluationLimit('Native advisor experiment requires an auditable agent run')
        return run

    def _prepare(self,kwargs):
        if any(str(tool.get('type','')).startswith('tool_search_tool_') for tool in kwargs.get('tools',[])):
            raise EvaluationLimit('Native tool-search execution usage is not bounded by this campaign counter; no paid request sent')
        run=self._run()
        if kwargs.get('model')!=MODEL:raise EvaluationLimit('Native advisor executor must be Haiku 5.5')
        result={**kwargs,'betas':list(dict.fromkeys([*kwargs.get('betas',[]),BETA]))}
        result['output_config']={**kwargs.get('output_config',{}),'effort':self.effort}
        tools=[t for t in kwargs.get('tools',[]) if t.get('name')!='advisor']
        calls=set();results=set()
        for message in kwargs.get('messages',[]):
            content=message.get('content',[])
            if not isinstance(content,list):continue
            for block in content:
                data=block if isinstance(block,dict) else block.model_dump(mode='json')
                if data.get('type')=='server_tool_use' and data.get('name')=='advisor':calls.add(data['id'])
                if data.get('type')=='advisor_tool_result':results.add(data['tool_use_id'])
        pending=bool(calls-results)
        if not self.state.used(run) or pending:
            tool={'type':'advisor_20260301','name':'advisor','model':self.advisor,'max_uses':self.state.max_consultations,'max_tokens':self.advisor_output}
            if self.cache_ttl is not None:tool['caching']={'type':'ephemeral','ttl':self.cache_ttl}
            tools.append(tool)
        if any(m.get('role')=='assistant' for m in kwargs.get('messages',[])):
            # Anthropic recommends a second-turn nudge for Haiku executors
            # that have not consulted yet. Do not mutate persisted history.
            messages=list(kwargs.get('messages',[]))
            insertion=next(i for i,m in enumerate(messages) if m.get('role')=='assistant')
            # Keep this virtual instruction at the SAME prefix position on
            # later requests; appending and then dropping it breaks advisor caches.
            messages.insert(insertion,{'role':'user','content':
                '[OpenTakeoff] Consult the available advisor once now only after reading the source or canonical facts needed for the requested decision. '
                'Inventory metadata and empty search results are not sufficient evidence; read the missing facts first. '
                'For a user-requested multi-stage audit, consult again after new evidence at the requested stages, within the run cap. '
                'Ask for a concise correction grounded in those results. Then continue the original user task, '
                'including remaining authorized tool reads and verification. Consulting is an intermediate step, '
                'not a request to stop or ask permission. Do not repeat completed reads.'})
            result['messages']=messages
        result['tools']=tools
        return result

    def count_tokens(self,**kwargs):
        return self.original.count_tokens(**self._prepare(kwargs))

    def create(self,**kwargs):
        raise EvaluationLimit('Native advisor prototype requires the monitored streaming path')

    def stream(self,**kwargs):
        request=self._prepare(kwargs);run=self._run()
        counted=self.original.count_tokens(**{k:request[k] for k in ('model','messages','system','tools','betas') if k in request})
        # Exhausted runs remove the advisor tool only after every pending result
        # is present. Such requests can execute Haiku alone; keep its full hold.
        advisor_uses = self.state.max_consultations if any(
            tool.get('type') == 'advisor_20260301' for tool in request.get('tools', [])) else 0
        identifier=self.budget.reserve_advisor(counted.input_tokens,request['max_tokens'],self.advisor,self.advisor_output,advisor_uses)
        manager=self.original.stream(**request)
        outer=self

        class Stream:
            def __enter__(self):
                self.inner=manager.__enter__();self.recorded=False;self.advisor_ids=set()
                return self

            def __exit__(self,*args):return manager.__exit__(*args)

            @property
            def current_message_snapshot(self):return self.inner.current_message_snapshot

            @property
            def text_stream(self):
                for event in self.inner:
                    if event.type=='content_block_start':
                        block=event.content_block
                        if block.type=='server_tool_use' and block.name=='advisor':
                            if not advisor_uses:
                                raise EvaluationLimit('Unrequested advisor consultation; executor-only hold retained')
                            if block.id not in self.advisor_ids and self.advisor_ids:
                                raise EvaluationLimit('Only one advisor consultation is reserved per provider request')
                            outer.state.observe(run,block.id)
                            self.advisor_ids.add(block.id)
                        if block.type=='text' and block.text:yield block.text
                    elif event.type=='content_block_delta' and event.delta.type=='text_delta':
                        yield event.delta.text

            def get_final_message(self):
                response=self.inner.get_final_message()
                for block in response.content:
                    if getattr(block,'type',None)=='advisor_tool_result':
                        result=getattr(block,'content',None)
                        data=block.model_dump(mode='json')
                        values=data.get('content')
                        values=values if isinstance(values,list) else [values]
                        safe=[{k:v[k] for k in ('type','error_code') if k in v} for v in values if isinstance(v,dict)]
                        logging.getLogger(__name__).warning('Advisor result metadata run=%s result=%s',run,safe)
                if not self.recorded:
                    outer.budget.settle_advisor(identifier,response.usage.model_dump(mode='json'))
                    self.recorded=True
                return response

        return Stream()


class CampaignAdvisorProvider:
    model=MODEL
    requires_counted_context=True
    native_advisor=True
    def __init__(self,client,budget,advisor=SONNET_MODEL,state=None,effort='medium',cache_ttl='5m',max_consultations=1,advisor_output=2048):
        if advisor not in (SONNET_MODEL,OPUS_MODEL):raise EvaluationLimit('Unauthorized native advisor model')
        self.client=client.with_options(max_retries=0);self.budget=budget
        if type(max_consultations) is not int or not 1<=max_consultations<=4:
            raise EvaluationLimit('Advisor consultation limit must be 1–4')
        self.advisor=advisor;self.state=state or AdvisorState(max_consultations)
        if effort not in ('low','medium','high'):raise EvaluationLimit('Unsupported native advisor executor effort')
        self.effort=effort
        if cache_ttl not in (None,'5m','1h'):raise EvaluationLimit('Unsupported advisor cache TTL')
        if type(advisor_output) is not int or not 1024<=advisor_output<=4096:
            raise EvaluationLimit('Advisor output limit must be 1024–4096')
        self.advisor_output=advisor_output
        self.cache_ttl=cache_ttl
        self.messages=AdvisorMessages(self.client,budget,advisor,self.state,effort,cache_ttl,advisor_output)

    def with_options(self,**kwargs):
        kwargs['max_retries']=0
        return CampaignAdvisorProvider(self.client.with_options(**kwargs),self.budget,self.advisor,self.state,self.effort,self.cache_ttl,self.state.max_consultations,self.advisor_output)

    def __getattr__(self,name):return getattr(self.client,name)
