"""The public demo plan set (65 pages) the reader tests once read. It is a real third-party plan set and is not
shipped in the open-source tree; set OTP_TEST_DEMO_PLANS to its path to run those tests."""
import os
from pathlib import Path

import pytest

PATH = Path(os.environ.get("OTP_TEST_DEMO_PLANS") or Path(__file__).parent / "fixtures" / "demo-plans.pdf")
REASON = "the demo plan set is not shipped in the open-source tree (set OTP_TEST_DEMO_PLANS to run)"
needed = pytest.mark.skipif(not PATH.exists(), reason=REASON)


def require() -> Path:
    if not PATH.exists():
        pytest.skip(REASON)
    return PATH
