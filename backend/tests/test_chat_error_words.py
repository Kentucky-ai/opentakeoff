"""The Assistant names an ended Kentucky AI sign-in and a Kentucky AI failure in words a person acts on (QA 2026-11-30:
both read "provider_unreachable")."""
import chat_runtime
import kentucky_ai
from agent_runtime.cerebras_provider import ProviderFailure


class _Status(Exception):
    def __init__(self, status):
        self.status_code = status
        super().__init__(f"status {status}")


def test_an_ended_sign_in_says_sign_in_again():
    for e in (kentucky_ai.PaidFeatureLocked("hosted_models", signed_in=False),
              ProviderFailure("request failed", 401, "provider_access_denied"),
              _Status(401)):
        code, message = chat_runtime.classify_error(e)
        assert code == "signed_out", e
        assert message.startswith("Your Kentucky AI sign-in ended. Sign in again")


def test_a_platform_failure_says_try_again():
    for e in (kentucky_ai.PaidServiceError("Kentucky AI answered 500"),
              ProviderFailure("request failed", 500, "provider_failure"),
              ProviderFailure("request failed", 502, "provider_failure"),
              _Status(500)):
        code, message = chat_runtime.classify_error(e)
        assert code == "service_error", e
        assert message.startswith("Kentucky AI had a problem. Try again")


def test_the_others_keep_their_meaning():
    assert chat_runtime.classify_error(kentucky_ai.PaidServiceError("Kentucky AI could not be reached (ConnectError)"))[0] == "provider_unreachable"
    assert chat_runtime.classify_error(kentucky_ai.PaidServiceError("Kentucky AI answered 429"))[0] == "rate_limited"
    assert chat_runtime.classify_error(ProviderFailure("request failed", 403, "provider_access_denied"))[0] == "key_rejected"
    assert chat_runtime.classify_error(ProviderFailure("request failed", 429, "provider_rate_limited"))[0] == "rate_limited"
    assert chat_runtime.classify_error(ProviderFailure("stream failed", None, "provider_failure"))[0] == "provider_unreachable"
    assert chat_runtime.classify_error(_Status(503))[0] == "overloaded"


def test_the_chat_route_answers_them_with_their_codes(monkeypatch):
    import main
    assert main._CHAT_ERROR_HTTP["signed_out"] == 403, "never 401: that would sign the app's own session out"
    assert main._CHAT_ERROR_HTTP["service_error"] == 502
