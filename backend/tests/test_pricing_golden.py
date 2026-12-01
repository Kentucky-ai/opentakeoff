"""Legacy price_model contract, captured from main c832cd7 before any changes.

All rates are fictitious. Existing keys/values are pinned recursively; later
features may add keys, but must never rewrite these fixtures or this test.

One owner-directed revision (2026-10-31, e2e round 4 "pennies"): the money values were
re-pinned when the engine moved to per-line rounding — a line costs its printed quantity
(2 decimals, half up) × its printed unit cost; it sells at that cost marked up, rounded once;
sections are sums of lines; each markup is its rate × its printed base. These fixtures'
3-decimal quantities (103.125, 117.375, 2.125) print as 103.13, 117.38, 2.13, so each line,
and every total built from them, moved by the cents that printing implies. No key, input or
structure changed.
"""
import json
from pathlib import Path

import pytest

import pricing
import settings
from modules.estimator_guide.model import WorksheetModel


FIXTURES = json.loads((Path(__file__).parent / "fixtures" / "pricing_golden.json").read_text())


def assert_legacy(actual, expected):
    if isinstance(expected, dict):
        for key, value in expected.items():
            assert key in actual, key
            assert_legacy(actual[key], value)
    elif isinstance(expected, list):
        assert len(actual) == len(expected)
        for a, e in zip(actual, expected):
            assert_legacy(a, e)
    else:
        assert actual == expected


@pytest.mark.parametrize("fixture", FIXTURES, ids=lambda f: f["name"])
def test_legacy_pricing_output(fixture, monkeypatch):
    monkeypatch.setattr(settings, "get_settings", lambda: dict(fixture["settings"]))
    # These were captured when a new estimate started at 6% tax; a company now starts at 0 until it types a rate, so the
    # fixtures state their 6% rather than inherit it. No expected number changes.
    model = WorksheetModel.model_validate({"tax_rate_pct": 6.0, **fixture["model"]})
    before = model.model_dump(mode="json")
    assert_legacy(pricing.price_model(model, fixture["pricing"]), fixture["expected"])
    assert model.model_dump(mode="json") == before
