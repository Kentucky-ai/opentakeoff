"""How customer-facing text names the bidding company.

Proposals, RFQ emails, RFI letters and AI prompts print the tenant's own company name
when it is set, and a neutral phrase when it is not.
"""
from __future__ import annotations

import product

# Printed where the company name is missing / used as a signature.
COMPANY = product.TENANT_NAME or ""
# Short form used in a few captions ("Acme Flooring · Date").
SHORT = product.TENANT_NAME or ""
# How prompts / notes refer to the bidder.
BIDDER = "the bidder"
OUR = "our company"


def prepared_by() -> str:
    """'<tenant> with OpenTakeoff', or just 'OpenTakeoff' when no tenant name is set."""
    return f"{product.TENANT_NAME} with OpenTakeoff" if product.TENANT_NAME else "OpenTakeoff"

