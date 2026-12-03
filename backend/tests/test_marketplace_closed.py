"""The Marketplace opened Dec 1 (owner 2026-11-21): open by default; OTP_MARKETPLACE_OPEN=0 closes it (no paid feature,
free or paid, and the app is told to hide it)."""
import pytest

import kentucky_ai


@pytest.fixture
def closed(monkeypatch):
    monkeypatch.setenv("OTP_MARKETPLACE_OPEN", "0")


def test_open_by_default(monkeypatch):
    """Closed by default, a signed-in company's Plan Indexer and AI models read as switched off (2026-12-03)."""
    monkeypatch.delenv("OTP_MARKETPLACE_OPEN", raising=False)
    assert kentucky_ai.marketplace_open() is True
    for off in ("0", "false", "off"):
        monkeypatch.setenv("OTP_MARKETPLACE_OPEN", off)
        assert kentucky_ai.marketplace_open() is False


def test_no_feature_while_closed(closed, monkeypatch):
    import kentucky_link
    monkeypatch.setattr(kentucky_link, "extensions", lambda force=False: {"connected": True, "extensions": ["plan-indexer", "teams"]})
    assert not any(kentucky_ai.me()["features"].values())
    assert kentucky_ai.has("plan_indexer") is False
    with pytest.raises(kentucky_ai.PaidFeatureLocked) as e:
        kentucky_ai.require("plan_indexer")
    assert "isn't available yet" in str(e.value)


def test_auth_config_says_closed(closed):
    import main
    assert main.auth_config()["marketplace_open"] is False


def test_auth_config_says_open(monkeypatch):
    monkeypatch.setenv("OTP_MARKETPLACE_OPEN", "1")
    import main
    assert main.auth_config()["marketplace_open"] is True
