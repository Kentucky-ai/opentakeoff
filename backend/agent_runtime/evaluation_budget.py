"""A live evaluation reserves a conservative token-cost ceiling before each call."""
import math
from dataclasses import dataclass


class EvaluationLimit(RuntimeError):
    pass


def observed_usage(usage):
    """Missing input/output usage cannot release a durable cost reservation."""
    result={}
    for key in ('input_tokens','output_tokens','cache_creation_input_tokens','cache_read_input_tokens'):
        value=usage.get(key) if isinstance(usage,dict) else getattr(usage,key,None)
        if value is None and key.startswith('cache_'):value=0
        if type(value) is int and value>=0:result[key]=value
    return result


@dataclass
class EvaluationBudget:
    max_usd: float
    input_ceiling_per_million: float
    output_ceiling_per_million: float
    max_calls: int = 20
    max_input_tokens: int = 200000
    reserved_usd: float = 0
    calls: int = 0

    def __post_init__(self):
        if any(not math.isfinite(v) or v <= 0 for v in (self.max_usd, self.input_ceiling_per_million, self.output_ceiling_per_million)):
            raise ValueError("approved budget and conservative rate ceilings must be positive finite values")
        if not 1 <= self.max_calls <= 500 or not 1 <= self.max_input_tokens <= 1000000:
            raise ValueError("evaluation call/input limits are out of bounds")

    def reserve(self, input_tokens: int, output_tokens: int) -> None:
        if type(input_tokens) is not int or input_tokens < 0 or type(output_tokens) is not int or output_tokens <= 0:
            raise EvaluationLimit("invalid token reservation; no model call sent")
        if self.calls >= self.max_calls or input_tokens > self.max_input_tokens:
            raise EvaluationLimit("evaluation call or input-token allowance exhausted before this model call")
        # Token counters can differ slightly from billed usage; ceilings must
        # include cache-write rates. Do not release reservations on errors.
        estimate = ((math.ceil(input_tokens * 1.1) + 128) * self.input_ceiling_per_million
                    + output_tokens * self.output_ceiling_per_million) / 1000000
        if self.reserved_usd + estimate > self.max_usd:
            raise EvaluationLimit("evaluation spending ceiling exhausted before this model call")
        self.reserved_usd += estimate
        self.calls += 1


class BudgetedMessages:
    def __init__(self, messages, budget: EvaluationBudget):
        self.original = messages
        self.budget = budget
        self.usage = []

    def _reserve(self, kwargs):
        count_args = {k: kwargs[k] for k in ("model", "messages", "system", "tools") if k in kwargs}
        counted = self.original.count_tokens(**count_args)
        return self.budget.reserve(counted.input_tokens, kwargs["max_tokens"])

    def _observed_usage(self, usage):
        return observed_usage(usage)

    def stream(self, **kwargs):
        reservation = self._reserve(kwargs)
        manager = self.original.stream(**kwargs)
        wrapper = self

        class Stream:
            def __enter__(self):
                self.inner = manager.__enter__()
                return self

            def __exit__(self, *args):
                return manager.__exit__(*args)

            @property
            def text_stream(self):
                return self.inner.text_stream

            @property
            def current_message_snapshot(self):
                return self.inner.current_message_snapshot

            def get_final_message(self):
                result = self.inner.get_final_message()
                usage = result.usage
                if not getattr(self, "recorded", False):
                    row = wrapper._observed_usage(usage)
                    # Only the Cerebras-specific durable ledger settles valid
                    # complete usage. Failed/missing usage retains its allowance.
                    if reservation is not None and hasattr(wrapper.budget, "settle") and usage is not None:
                        wrapper.budget.settle(reservation, row)
                    wrapper.usage.append(row)
                    self.recorded = True
                return result

        return Stream()


class BudgetedProvider:
    def __init__(self, client, budget: EvaluationBudget):
        self.client = client
        self.messages = BudgetedMessages(client.messages, budget)

    def __getattr__(self, name):
        return getattr(self.client, name)
