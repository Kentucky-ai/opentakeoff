import json

import pytest

import ai_log
from agent_runtime import runs


def test_haiku_long_context_cliff_includes_cached_prompt_tokens():
    usage=dict(input_tokens=50_000,cache_read_input_tokens=50_000,output_tokens=100)
    normal=(50_000*.1+50_000*.01+100*.5)/1_000_000
    assert ai_log._cost_usd('claude-haiku-5-5',usage)==pytest.approx(normal)
    usage['cache_read_input_tokens']+=1
    assert ai_log._cost_usd('claude-haiku-5-5',usage)==pytest.approx(5*(normal+.01/1_000_000))


def test_turn_rollup_uses_actual_cache_counts_and_maximum_prompt():
    records=[dict(turn_id='turn',model='claude-haiku-5-5',usage=dict(input_tokens=500,cache_read_input_tokens=500)),
             dict(turn_id='turn',model='claude-haiku-5-5',usage=dict(input_tokens=200,cache_read_input_tokens=1000,cache_creation_input_tokens=800))]
    result=ai_log.rollup(records,'turn_id')['turn']
    assert result['calls']==2 and result['max_prompt_tokens']==2000
    assert result['cache_hit_rate']==.5


def test_logged_call_has_run_identity_and_actual_prompt_metric(tmp_path,monkeypatch):
    from collab import workspace
    monkeypatch.setattr(workspace,'enabled',lambda:False)
    monkeypatch.setattr(ai_log,'LOG_PATH',tmp_path/'ai.jsonl')
    with runs.bind('run_'+'a'*32,'Fictional Estimator'):
        ai_log.log_call(model='claude-haiku-5-5',kind='assistant',usage=dict(input_tokens=10,cache_read_input_tokens=30,cache_creation_input_tokens=20))
    record=json.loads(ai_log.LOG_PATH.read_text())
    assert record['turn_id']=='run_'+'a'*32 and record['prompt_tokens']==60
    assert runs.current_id() is None
