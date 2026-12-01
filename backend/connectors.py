"""Which AI connectors may drive this app over MCP.

Owner + owner 2026-11-21: "MCP is open to anyone signed in. It's not in the marketplace. The official opentakeoff-mcp just
works once you're signed in. The sign-in is what keeps out unauthorized MCP/API: no valid account token, no access.
Third-party connectors wait for the marketplace."

Every MCP call names its connector in the ``X-OTP-Connector`` header ("name/version"). The app answers:
- no Kentucky AI sign-in on this app (or the platform refused its key): refused, "sign in to Kentucky AI (free)";
- the official OpenTakeoff connector (``opentakeoff-mcp``): allowed, no marketplace step;
- a connector the company added from the Marketplace (``connector:<name>``), only once the Marketplace is open;
- nothing else.

What this can and cannot do, said plainly: the app runs on the person's own computer, so a program that copies the local
token and lies about its name is not stopped by a header. It stops every honest unapproved connector and makes using one
a deliberate workaround. The tamper-proof step is a key Kentucky AI signs for each approved connector, checked here;
``SIGNED_KEYS_REQUIRED`` is where that check goes once the platform issues them.
"""
from __future__ import annotations

HEADER = "x-otp-connector"
OFFICIAL = frozenset({"opentakeoff-mcp"})
PREFIX = "connector:"
SIGNED_KEYS_REQUIRED = False      # turns on when the Marketplace signs connector keys (Kentucky AI side)


def name_of(header_value: str | None) -> str:
    """'opentakeoff-mcp/0.10.0' -> 'opentakeoff-mcp' (lowercase); '' when missing."""
    return (header_value or "").strip().split("/", 1)[0].strip().lower()


def approved() -> set[str]:
    """Connector names the company may use: the official one plus every ``connector:<name>`` Marketplace extension."""
    out = set(OFFICIAL)
    try:
        import kentucky_ai
        if not kentucky_ai.marketplace_open():
            return out   # third-party connectors wait for the Marketplace

        import kentucky_link
        for ext in kentucky_link.extensions().get("extensions") or []:
            if isinstance(ext, str) and ext.lower().startswith(PREFIX):
                out.add(ext[len(PREFIX):].strip().lower())
    except Exception:  # noqa: BLE001 - offline / signed out: only the official connector
        pass
    return out


def refusal(header_value: str | None) -> str | None:
    """None when the connector may drive the app, else the sentence to answer with."""
    name = name_of(header_value)
    if not name:
        return ("This AI connector doesn't say which connector it is. Use the OpenTakeoff connector "
                "(Settings → Account & AI → Connect your own AI agent).")
    if name in OFFICIAL or name in approved():   # the official connector never needs the Marketplace list
        return None
    return (f"The \"{name}\" connector isn't approved for OpenTakeoff yet. Use the OpenTakeoff connector "
            "(Settings → Account & AI → Connect your own AI agent).")


SIGN_IN = "Sign in to Kentucky AI (free) to connect an AI agent: Settings → Account & AI → Sign in."


def account_refusal() -> str | None:
    """None when this computer holds a Kentucky AI sign-in, else the sentence to answer with.

    Local only, on every MCP call (owner 2026-11-21: "check the signed-in token on the computer on each call, not a call to
    our servers every time"): it reads the stored sign-in and never refreshes a token or asks the platform. That keeps
    an agent fast and working offline. The platform still decides: a refresh it refuses (the session was ended, access
    withdrawn, 90 days unused) signs the app out, and from then on this answers "sign in"."""
    try:
        import ka_account
        if ka_account.signed_in() or ka_account.sign_in_switched_off():
            return None   # signed in, or sign-in switched off (OTP_REQUIRE_SIGN_IN=0: a developer checkout, e2e, a self-host)
    except Exception:  # noqa: BLE001 - no account module / unreadable store: not signed in
        pass
    return SIGN_IN
