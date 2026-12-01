"""Compatibility alias for the Flooring suite's spec_gaps workflow."""
import sys
from suites.flooring.engines import spec_gaps as _moved
sys.modules[__name__] = _moved
