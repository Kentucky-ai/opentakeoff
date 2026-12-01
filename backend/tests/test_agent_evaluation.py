"""Runtime grades follow saved effects; prose and unapproved budgets cannot pass."""
from types import SimpleNamespace
import copy

import pytest

from agent_runtime.receipts import KEY
from agent_runtime.evaluation_budget import BudgetedMessages, EvaluationBudget, EvaluationLimit
from agent_runtime.transport import backend_transport, client_factory


def test_live_budget_refuses_before_a_paid_messages_call():
    calls = []
    real = SimpleNamespace(count_tokens=lambda **kw: SimpleNamespace(input_tokens=10000),
                           stream=lambda **kw: calls.append(kw))
    wrapped = BudgetedMessages(real, EvaluationBudget(.001, 100, 100))
    with pytest.raises(EvaluationLimit, match="before this model call"):
        wrapped.stream(model="concrete-fixture-model", messages=[], max_tokens=3000)
    assert calls == []


def test_transport_override_is_trusted_and_does_not_leak_after_failure():
    factory = object()
    assert client_factory() is None

    with pytest.raises(ValueError):
        with backend_transport(factory):
            assert client_factory() is factory
            raise ValueError("stop evaluation")
    assert client_factory() is None


