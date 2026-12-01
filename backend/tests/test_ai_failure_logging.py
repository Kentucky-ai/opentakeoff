"""Provider failure metadata survives without copying upstream bodies or headers."""
import json
import pytest
import ai_log
from agent_runtime.cerebras_provider import ProviderFailure


@pytest.mark.parametrize('status', [400, 503])
def test_failed_call_retains_safe_status_and_reraises(tmp_path, monkeypatch, status):
    path = tmp_path / 'calls.jsonl'
    monkeypatch.setattr(ai_log, 'LOG_PATH', path)
    monkeypatch.setattr('collab.workspace.enabled', lambda: False)
    error = ProviderFailure('upstream request failed', status_code=status)
    error.body = {'secret': 'never-log-body'}
    error.detail = 'never-log-detail'
    error.headers = {'authorization': 'never-log-header'}
    with pytest.raises(ProviderFailure) as caught:
        with ai_log.timed_call(model='test', kind='assistant', project_id='fixture'):
            raise error
    assert caught.value is error
    record = json.loads(path.read_text())
    assert record['provider_status'] == status
    assert record['provider_category'] == 'provider_failure'
    assert record['usage'] == {} and record['latency_ms'] >= 0
    assert 'never-log' not in path.read_text()


def test_untrusted_diagnostic_fields_are_not_persisted(tmp_path, monkeypatch):
    path = tmp_path / 'calls.jsonl'
    monkeypatch.setattr(ai_log, 'LOG_PATH', path)
    monkeypatch.setattr('collab.workspace.enabled', lambda: False)
    ai_log.log_call(model='test', kind='assistant', error='failed',
                    provider_status='not-a-status', provider_category='private-data')
    row = json.loads(path.read_text())
    assert 'provider_status' not in row and 'provider_category' not in row
