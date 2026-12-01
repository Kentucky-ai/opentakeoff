"""The same paid evaluation allowance survives failures and independent runners."""
from concurrent.futures import ProcessPoolExecutor
import json
import os

import pytest
from agent_runtime.evaluation_ledger import LedgerBudget
from agent_runtime.evaluation_budget import EvaluationLimit


def ledger(path, **kwargs):
    return LedgerBudget(path, model="gpt-oss-120b", max_usd=.25,
                        input_ceiling_per_million=1, output_ceiling_per_million=1, **kwargs)


def attempt(path):
    try:
        ledger(path).reserve(100000, 10000)
        return True
    except EvaluationLimit:
        return False


def test_budget_is_not_reset_by_a_new_process_or_failed_call(tmp_path):
    path = tmp_path / "budget.json"
    first = ledger(path); first.reserve(100000, 10000)
    second = ledger(path); second.reserve(100000, 10000)
    with pytest.raises(EvaluationLimit, match="spending ceiling"):
        ledger(path).reserve(100000, 10000)
    assert json.loads(path.read_text())["calls"] == 2
    assert second.reserved_usd > first.reserved_usd
    if os.name == "posix":   # Windows has no POSIX permission bits
        assert path.stat().st_mode & 0o777 == 0o600


def test_concurrent_workers_cannot_overdraw_shared_allowance(tmp_path):
    path = tmp_path / "budget.json"
    with ProcessPoolExecutor(max_workers=4) as pool:
        results = list(pool.map(attempt, [path] * 8))
    assert sum(results) == 2
    stored = json.loads(path.read_text())
    assert stored["calls"] == 2 and stored["reserved_usd"] <= .25


@pytest.mark.parametrize("contents", ["bad json", '{}', '{"authorization":null}',
    '{"authorization":{"model":"other"},"calls":0,"reserved_usd":0}'])
def test_unreadable_or_different_authorization_is_never_reset(tmp_path, contents):
    path = tmp_path / "budget.json"; path.write_text(contents)
    with pytest.raises(EvaluationLimit):
        ledger(path).reserve(1000, 1000)
    assert path.read_text() == contents


def test_shared_call_cap_applies_across_runner_instances(tmp_path):
    path = tmp_path / "budget.json"
    ledger(path, max_calls=1).reserve(1000, 1000)
    with pytest.raises(EvaluationLimit, match="call or input"):
        ledger(path, max_calls=1).reserve(1000, 1000)


def test_success_settles_only_its_own_reservation_and_never_refunds_twice(tmp_path):
    path = tmp_path / "budget.json"
    first = ledger(path)
    identity = first.reserve(100000, 10000)
    failed = ledger(path)
    failed.reserve(100000, 10000)
    before = failed.reserved_usd
    first.settle(identity, {"input_tokens": 1000, "output_tokens": 200})
    stored = json.loads(path.read_text())
    assert stored["reserved_usd"] < before and stored["reserved_usd"] > .12
    assert stored["calls"] == 2 and stored["settled_calls"] == 1 and len(stored["pending"]) == 1
    snapshot = path.read_text()
    first.settle(identity, {"input_tokens": 1000, "output_tokens": 200})
    assert path.read_text() == snapshot


@pytest.mark.parametrize("usage", [{}, {"input_tokens": 100, "output_tokens": 0},
    {"input_tokens": True, "output_tokens": 100}, {"input_tokens": 100, "output_tokens": -1},
    {"input_tokens": 100, "output_tokens": 100, "cache_read_input_tokens": 1}])
def test_missing_or_invalid_usage_keeps_full_allowance(tmp_path, usage):
    budget = ledger(tmp_path / "budget.json")
    identity = budget.reserve(10000, 1000)
    before = budget.path.read_text()
    budget.settle(identity, usage)
    assert budget.path.read_text() == before


def test_over_limit_usage_stops_without_releasing_reservation(tmp_path):
    budget = ledger(tmp_path / "budget.json")
    identity = budget.reserve(1000, 100)
    before = budget.path.read_text()
    with pytest.raises(EvaluationLimit, match="exceeded"):
        budget.settle(identity, {"input_tokens": 1001, "output_tokens": 99})
    assert budget.path.read_text() == before


def test_legacy_allowances_remain_held_when_new_requests_settle(tmp_path):
    path = tmp_path / "budget.json"
    budget = ledger(path)
    budget.reserve(100000, 10000)
    old = json.loads(path.read_text())
    old.pop("pending"); old.pop("settled_calls"); old["version"] = 1
    path.write_text(json.dumps(old))
    identity = budget.reserve(1000, 1000)
    budget.settle(identity, {"input_tokens": 100, "output_tokens": 100})
    assert budget.reserved_usd > old["reserved_usd"]
