"""Compatibility alias for the Flooring suite's risk workflow."""
import sys
from suites.flooring.engines import risk as _moved
sys.modules[__name__] = _moved
