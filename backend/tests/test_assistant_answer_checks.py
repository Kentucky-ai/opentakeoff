"""The answer is shown only after the turn's checks let it stand (audit 2026-10-22, DeepSeek in the sandbox)."""
import chat_runtime
from types import SimpleNamespace as Block

import agent_tools

CITED = {"kind": "citations", "citations": [
    {"row_key": "100", "column": "FLOOR", "text": "RF-1"}, {"row_key": "101", "column": "FLOOR", "text": "RF-1"}]}


WRONG = "| Room | Floor |\n|---|---|\n| 100 | CPTT-1 |\n| 101 | CPTT-1 |"
RIGHT = "| Room | Floor |\n|---|---|\n| 100 | RF-1 |\n| 101 | RF-1 |"


def test_the_demo_ceiling_says_so_instead_of_trial_ended():
    """Audit 2026-10-22: at the demo's daily ceiling a visitor read "the trial has ended ... Upgrade to keep going"."""
    err = type("APIStatusError", (Exception,), {})("402")
    err.status_code, err.body = 402, {"error": {"type": "sandbox_ai_paused", "message": "paused"}}
    code, text = chat_runtime.classify_error(err)
    assert code == "sandbox_ai_paused" and "demo" in text and "trial has ended" not in text




def test_the_companys_spending_limit_is_said_in_kentucky_ais_words_not_trial_ended():
    """Platform e2e 2026-11-24: the company's own monthly limit on Kentucky AI read "the trial has ended ... Upgrade"."""
    err = type("APIStatusError", (Exception,), {})("402")
    msg = "This would go over your monthly limit of $25.00: $43.57 is already used or set aside this month."
    err.status_code, err.body = 402, {"error": {"type": "insufficient_quota", "code": "spend_limit", "message": msg}}
    code, text = chat_runtime.classify_error(err)
    assert code == "plan_limit" and msg in text and "trial" not in text and "Upgrade" not in text
    bare = type("APIStatusError", (Exception,), {})("402")
    bare.status_code, bare.body = 402, {}
    assert chat_runtime.classify_error(bare)[0] == "plan_limit"        # no words from the service: the old line
