"""What this process is: an OpenTakeoff app, and how it presents itself.

This module is the one home for the app's identity:

- **Branding** — the name the UI and the assistant answer to (``BRAND``).
- **Tenant** — the customer company this process serves (``TENANT_NAME``).
- **Terms** — the Terms of Service version a seat must have accepted (``TERMS_VERSION``).
- **Public info** — what the UI may read before sign-in (``public_info``).

Accounts are per-person email + password seats (``otp_users``), or the one local seat in local mode; AI calls run on
Kentucky AI's hosted models; the library starts blank.
"""
from __future__ import annotations

import os

import suites

PRODUCT = "opentakeoff"

# The customer company this tenant serves, shown in the header ("Acme Flooring").
TENANT_NAME = os.getenv("OTP_TENANT_NAME", "").strip()

# The Terms of Service version a seat must have accepted to sign in (clickwrap). Bump it
# when backend/legal/terms.md changes materially and every seat re-accepts at next sign-in.
TERMS_VERSION = os.getenv("OTP_TERMS_VERSION", "v2.0-agpl").strip() or "v2.0-agpl"

BRAND = {"key": PRODUCT, "name": "OpenTakeoff", "assistant": "Assistant", "company": "Kentucky AI"}


def ai_included() -> bool:
    """The signed-in Kentucky AI account provides hosted models (so a missing AI is an outage, not a missing key)."""
    try:
        import kentucky_ai
        return kentucky_ai.has("hosted_models")
    except Exception:  # noqa: BLE001 - an unreadable account reads as "no hosted AI"
        return False


def public_info() -> dict:
    """What the UI needs before sign-in. No secrets, no roster."""
    return {
        "product": BRAND["key"],
        "name": BRAND["name"],
        "assistant": BRAND["assistant"],
        "tenant": TENANT_NAME,
        "login": "email",
        "terms_url": "/terms",
        "terms_version": TERMS_VERSION,
        # suites that are ON for a trade the company bids (owner 2026-10-31: nothing of a trade it did not pick shows;
        # the browser's useSuite reads this). General's folded trades are not suites. A project's own packages still
        # open their suite on that project (capabilities).
        "suites": sorted(s for s in suites.enabled() - suites.FOLDED_INTO_GENERAL if suites.company_bids(s)),
        "ai_included": ai_included(),
    }
