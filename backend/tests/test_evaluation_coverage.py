"""Release reporting must not turn broad offline coverage into live accuracy."""
import copy

import httpx
import agent_tools

from agent_runtime.cerebras_provider import CerebrasClient, provider_failure


def test_safe_provider_diagnostics_distinguish_access_and_rate_limits():
    from types import SimpleNamespace
    for status, category in [(401, "provider_access_denied"), (403, "provider_access_denied"), (429, "provider_rate_limited")]:
        error = provider_failure(SimpleNamespace(status_code=status, response=httpx.Response(status, text="private")), "safe")
        assert error.category == category and str(error) == "safe"
