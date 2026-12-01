"""The one HTTP client every mailbox call uses, so tests swap the transport (httpx.MockTransport) and no adapter can
follow a redirect off the provider's host."""
from __future__ import annotations

import httpx

TRANSPORT: httpx.BaseTransport | None = None   # tests: an httpx.MockTransport
TIMEOUT = 30.0


class ProviderError(Exception):
    """A provider refused or failed. ``reconnect`` = the grant is gone (revoked, expired, password change): the person
    connects again. Messages never carry a token or a provider response body."""

    def __init__(self, message: str, status: int = 0, *, reconnect: bool = False):
        super().__init__(message)
        self.status = status
        self.reconnect = reconnect


def client() -> httpx.Client:
    return httpx.Client(timeout=TIMEOUT, transport=TRANSPORT, follow_redirects=False)


def error_code(response: httpx.Response) -> str:
    """The provider's short error code (``invalid_grant``, ``ErrorAccessDenied``), never its whole body."""
    try:
        data = response.json()
    except ValueError:
        return ""
    err = data.get("error") if isinstance(data, dict) else None
    if isinstance(err, str):
        return err[:60]
    if isinstance(err, dict):
        return str(err.get("code") or err.get("status") or "")[:60]
    return ""


def check(response: httpx.Response, what: str) -> httpx.Response:
    if response.status_code < 400:
        return response
    code = error_code(response)
    reconnect = response.status_code == 401 or code in ("invalid_grant", "InvalidAuthenticationToken", "unauthorized_client")
    raise ProviderError(f"{what} failed ({response.status_code}{', ' + code if code else ''})", response.status_code,
                        reconnect=reconnect)
