"""Compatibility alias for the Flooring suite's compliance workflow."""
import sys
from suites.flooring.engines import compliance as _moved
sys.modules[__name__] = _moved
